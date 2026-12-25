#!/usr/bin/env python3
"""Importiert die HAGym-Übungsdatenbank (exercise_db/exercises.yaml) in eine HA-Instanz.

Ziele:
  DEV (Standard):  http://192.168.178.21:9123  ·  Token: ../runtime/secrets/ha-dev-token.txt
  PROD (nur mit Lucas-Freigabe!): --base-url http://192.168.178.2:8123 --token-file <pfad>

Der Import ist idempotent (Upsert): bestehende Übungen werden aktualisiert,
unbekannte neue angelegt. Übung→Muskel-Mappings werden über
assign_muscle_group_to_exercise gesetzt. Equipment aus dem `equipment:`-Abschnitt
der DB wird bei Bedarf per `ha_fitness.add_equipment`-Service angelegt (auf
einem Ziel ohne den neuen Service-Commit → Warnung + UI-Hinweis).

Aufruf:
  python3 scripts/import_exercise_db.py [--dry-run] [--base-url URL]
      [--token WERT] [--token-file PATH] [--db PATH]

Stdlib + PyYAML. LAN-Zugriffe laufen proxy-frei (ProxyHandler leer).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    print("FEHLER: PyYAML fehlt. Installieren: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

REPO_ROOT = Path(__file__).resolve().parent.parent          # .../HAGym/repo
PROJECT_ROOT = REPO_ROOT.parent                              # .../HAGym
DEFAULT_DB = REPO_ROOT / "exercise_db" / "exercises.yaml"
DEV_BASE = "http://192.168.178.21:9123"
DEV_TOKEN = PROJECT_ROOT / "runtime" / "secrets" / "ha-dev-token.txt"

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
ROLES = {"primary", "secondary", "stabilizer"}
METRIC_TYPES = {"strength", "bodyweight", "duration", "distance", "cardio", "hold", "custom"}


def log(msg: str) -> None:
    print(msg, flush=True)


def load_db(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("exercises"), list):
        raise SystemExit(f"Ungültige DB-Datei: {path} (erwarte 'exercises:'-Liste)")
    return data


def validate(data: dict) -> list[str]:
    """Strukturprüfung; gibt Liste von Fehlern zurück (leer = ok)."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    for i, ex in enumerate(data.get("exercises", [])):
        where = f"exercises[{i}]"
        ex_id = str(ex.get("id", "")).strip()
        if not ID_RE.match(ex_id):
            errors.append(f"{where}: id '{ex_id}' ungültig (erwartet klein/a-z0-9_)")
        elif ex_id in seen_ids:
            errors.append(f"{where}: doppelte id '{ex_id}'")
        seen_ids.add(ex_id)
        if not str(ex.get("name_en", "")).strip():
            errors.append(f"{where} ({ex_id}): name_en fehlt (Pflicht)")
        if not str(ex.get("name_de", "")).strip():
            errors.append(f"{where} ({ex_id}): name_de fehlt")
        if "equipment_ids" in ex:
            raw = ex.get("equipment_ids")
            if not isinstance(raw, list) or any(not isinstance(e, str) or not e.strip() for e in raw):
                errors.append(f"{where} ({ex_id}): equipment_ids muss eine Liste nicht-leerer Strings sein")
        mt = str(ex.get("metric_type", "strength")).strip()
        if mt not in METRIC_TYPES:
            errors.append(f"{where} ({ex_id}): metric_type '{mt}' ungültig")
        for m in ex.get("muscles", []) or []:
            role = str(m.get("role", "primary"))
            if role not in ROLES:
                errors.append(f"{where} ({ex_id}): muscle role '{role}' ungültig")
            wf = float(m.get("weight_factor", 1.0))
            if not 0.01 <= wf <= 2.0:
                errors.append(f"{where} ({ex_id}): weight_factor {wf} außerhalb 0.01–2.0")
    return errors


class HaClient:
    """Minimaler HA-REST-Client (services + states), proxy-frei."""

    def __init__(self, base_url: str, token: str):
        self.base = base_url.rstrip("/")
        self.token = token
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _request(self, method: str, path: str, payload: dict | None = None) -> tuple[int, str]:
        url = f"{self.base}{path}"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Content-Type", "application/json")
        try:
            with self._opener.open(req, timeout=30) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode("utf-8", "replace")
        except urllib.error.URLError as err:
            raise SystemExit(f"Verbindung zu {url} fehlgeschlagen: {err.reason}") from err

    def call_service(self, domain: str, service: str, data: dict) -> tuple[bool, str]:
        # Explizite None-Felder entfernen: HA-Service-Schemas (cv.string & Co.)
        # lehnen null ab (400) — optionale Felder müssen fehlen, nicht null sein.
        data = {k: v for k, v in data.items() if v is not None}
        status, body = self._request("POST", f"/api/services/{domain}/{service}", data)
        if status == 200:
            return True, ""
        snippet = body.strip().replace("\n", " ")[:300]
        return False, f"HTTP {status}: {snippet}"

    def get_state(self, entity_id: str) -> dict | None:
        status, body = self._request("GET", f"/api/states/{entity_id}")
        if status != 200:
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return None


def main() -> int:
    ap = argparse.ArgumentParser(description="HAGym-ÜbungsdatenBank importieren")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="Pfad zur exercises.yaml")
    ap.add_argument("--base-url", default=os.environ.get("HAGYM_BASE_URL", DEV_BASE),
                    help=f"HA-Basis-URL (Standard DEV: {DEV_BASE})")
    ap.add_argument("--token", default=None, help="Long-Lived-Token (alternativ --token-file)")
    ap.add_argument("--token-file", default=None, help="Datei mit Token (Standard DEV: runtime/secrets/ha-dev-token.txt)")
    ap.add_argument("--dry-run", action="store_true", help="nur validieren + planen, nichts schreiben")
    args = ap.parse_args()

    db_path = Path(args.db).expanduser()
    data = load_db(db_path)

    errors = validate(data)
    if errors:
        log("VALIDIERUNG FEHLGESCHLAGEN:")
        for e in errors:
            log(f"  - {e}")
        return 1
    exercises = data["exercises"]
    log(f"DB: {db_path} · Version {data.get('meta', {}).get('db_version')} · {len(exercises)} Übungen")

    # Ziel determination
    base = args.base_url.rstrip("/")
    is_dev = base in (DEV_BASE, "http://192.168.178.21:9123", "http://localhost:9123")
    token_file = args.token_file or (str(DEV_TOKEN) if is_dev else None)
    token = args.token
    if not token and token_file:
        tp = Path(token_file)
        if tp.exists():
            with tp.open("r", encoding="utf-8") as fh:
                bearer_text = tp.read_text(encoding='utf-8').strip()
                token = bearer_text
        else:
            log(f"FEHLER: Token-Datei {tp} fehlt. Token per --token WERT (--token-file).")
            return 1
    if not token:
        log("FEHLER: Kein Token (--token WERT oder --token-file). Für PROD einen Long-Lived-Token des Ziel-Users erstellen.")
        return 1

    log(f"Ziel: {base} ({'DEV' if is_dev else 'PROD/extern'})" + ("  [DRY-RUN]" if args.dry_run else ""))
    client = HaClient(base, token)

    # Verbindung + Equipment-Abgleich (Entity-Namen variieren zwischen Instanzen:
    # LIVE nutzt hafitness_*, DEV hagym_* — beide Varianten probieren)
    eq_state = None
    for name in ("sensor.hafitness_equipment_katalog", "sensor.hagym_equipment_katalog"):
        eq_state = client.get_state(name)
        if eq_state:
            break
    known_equipment: set[str] = set()
    if eq_state:
        attrs = (eq_state.get("attributes") or {})
        for item in attrs.get("equipment", []) or []:
            known_equipment.add(str(item.get("id", "")))
        log(f"Equipment im Ziel: {len(known_equipment)} Stück" + (f" ({', '.join(sorted(known_equipment))})" if known_equipment else ""))
    else:
        log("WARNUNG: sensor.hafitness_equipment_katalog nicht erreichbar — Equipment-Abgleich übersprungen.")

    declared_new_equipment = {str(e.get("id")): e for e in (data.get("equipment") or [])}

    # Deklariertes Equipment anlegen, falls im Ziel fehlend (add_equipment-Service)
    created_equipment: list[str] = []
    eq_service_missing = False
    for eq_id, decl in declared_new_equipment.items():
        if not eq_id or eq_id in known_equipment:
            continue
        if args.dry_run:
            log(f"  [dry-run] würde Equipment anlegen: {eq_id}")
            created_equipment.append(eq_id)
            continue
        payload = {
            "equipment_id": eq_id,
            "name": decl.get("name_de") or decl.get("name_en") or eq_id,
            "name_en": decl.get("name_en") or decl.get("name_de") or eq_id,
            "name_de": decl.get("name_de") or decl.get("name_en") or eq_id,
            "description": decl.get("description"),
            "icon": decl.get("icon"),
            "location": decl.get("location"),
            "enabled": bool(decl.get("enabled", True)),
            "sort_order": int(decl.get("sort_order", 100)),
        }
        ok, err = client.call_service("ha_fitness", "add_equipment", payload)
        if ok:
            known_equipment.add(eq_id)
            created_equipment.append(eq_id)
            log(f"  ✓ Equipment angelegt: {eq_id}")
        elif "404" in err:
            eq_service_missing = True
            log(f"  ⚠ add_equipment-Service nicht verfügbar auf Ziel — '{eq_id}' nicht angelegt")
        else:
            log(f"  ✗ Equipment '{eq_id}' anlegen fehlgeschlagen: {err}")

    missing_equipment: dict[str, list[str]] = {}

    ok_count = 0
    fail_count = 0
    for ex in exercises:
        ex_id = str(ex["id"]).strip()
        # M:N: equipment_ids-Liste (neu) mit Fallback auf altes Einzel-Feld.
        raw_eq = ex.get("equipment_ids")
        if raw_eq is None:
            single = str(ex.get("equipment_id") or "").strip()
            eq_ids = [single] if single else []
        else:
            if isinstance(raw_eq, str):
                raw_eq = [raw_eq]
            eq_ids: list[str] = []
            for e in raw_eq:
                val = str(e).strip()
                if val and val not in eq_ids:
                    eq_ids.append(val)
        for eq_id in eq_ids:
            if eq_id not in known_equipment and known_equipment:
                missing_equipment.setdefault(eq_id, []).append(ex_id)
        # Unbekanntes Equipment wird herausgefiltert (sichtbar im Abschlussbericht);
        # der nächste Import nach Anlage des Equipment vervollständigt die Links.
        known_eq_ids = [e for e in eq_ids if not known_equipment or e in known_equipment]

        if args.dry_run:
            log(f"  [dry-run] würde importieren: {ex_id} ({ex.get('name_de')}) → equipment_ids={known_eq_ids or '—'}")
            ok_count += 1
            continue

        payload = {
            "exercise_id": ex_id,
            "name_en": str(ex.get("name_en") or ex_id),
            "name_de": str(ex.get("name_de") or ex.get("name_en") or ex_id),
            "muscle_group": str(ex.get("muscle_group") or "") or None,
            "equipment": str(ex.get("equipment") or "") or None,
            "equipment_id": known_eq_ids[0] if known_eq_ids else None,
            "equipment_ids": known_eq_ids,
            "metric_type": str(ex.get("metric_type") or "strength"),
            "enabled": bool(ex.get("enabled", True)),
            "sort_order": int(ex.get("sort_order", 100)),
            "uses_bodyweight": bool(ex.get("uses_bodyweight", False)),
            "bodyweight_factor": float(ex.get("bodyweight_factor") or 1.0),
        }
        ok, err = client.call_service("ha_fitness", "add_exercise", payload)
        if not ok:
            log(f"  ✗ {ex_id}: add_exercise fehlgeschlagen — {err}")
            fail_count += 1
            continue

        # Muskel-Mappings: REPLACE (nicht nur assign) — sonst bleiben
        # veraltete Zuordnungen in der DB stehen, wenn die YAML sie entfernt.
        # Nur wenn die YAML `muscles` definiert; ohne Definition bleiben
        # ggf. handgepflegte Mappings unangetastet.
        muscles = ex.get("muscles") or []
        status = "ok"
        if muscles:
            m_ok, m_err = client.call_service(
                "ha_fitness", "replace_muscle_mappings_for_exercise", {
                    "exercise_id": ex_id,
                    "mappings": [
                        {
                            "muscle_group_id": str(m.get("group")),
                            "role": str(m.get("role", "primary")),
                            "weight_factor": float(m.get("weight_factor", 1.0)),
                        }
                        for m in muscles
                    ],
                })
            if not m_ok:
                status = f"mappings fehlgeschlagen — {m_err}"
        log(f"  ✓ {ex_id}: importiert ({status})")
        ok_count += 1

    # Neue Muskelgruppen (falls deklariert)
    for mg in data.get("muscle_groups") or []:
        if args.dry_run:
            log(f"  [dry-run] würde Muskelgruppe anlegen: {mg.get('id')}")
            continue
        ok, err = client.call_service("ha_fitness", "add_muscle_group", {
            "muscle_group_id": str(mg["id"]),
            "name_en": str(mg.get("name_en") or mg["id"]),
            "name_de": str(mg.get("name_de") or mg.get("name_en") or mg["id"]),
            "icon": mg.get("icon"),
            "body_region": mg.get("body_region"),
            "enabled": bool(mg.get("enabled", True)),
            "sort_order": int(mg.get("sort_order", 100)),
        })
        log(("  ✓ muscle_group " if ok else "  ✗ muscle_group ") + str(mg["id"]) + ("" if ok else f" — {err}"))
        if ok:
            ok_count += 1
        else:
            fail_count += 1

    # Readback-Verifikation: Übungskatalog-Sensor lesen und DB-IDs abgleichen
    if not args.dry_run:
        cat_state = None
        for name in ("sensor.hafitness_ubungskatalog", "sensor.hagym_ubungskatalog"):
            cat_state = client.get_state(name)
            if cat_state:
                break
        if cat_state:
            attrs = cat_state.get("attributes") or {}
            cat_exercises = attrs.get("exercises") or attrs.get("enabled_exercises") or []
            cat_ids = {str(e.get("id")) for e in cat_exercises if isinstance(e, dict)}
            db_ids = {str(e["id"]).strip() for e in exercises}
            missing = sorted(db_ids - cat_ids)
            log(f"Verifikation: Übungskatalog enthält {len(cat_ids)} Übungen; "
                f"aus der DB: {len(db_ids)}" + ("" if not missing else f"; FEHLT im Katalog: {', '.join(missing)}"))
            if missing:
                fail_count += len(missing)
        else:
            log("WARNUNG: Kein Übungskatalog-Sensor gefunden — Readback übersprungen.")

    # Abschlussbericht
    log("")
    if created_equipment:
        log(f"Equipment neu angelegt: {', '.join(sorted(created_equipment))}")
    if missing_equipment:
        log("⚠️  Fehlendes Equipment im Ziel (nicht deklariert → manuell anlegen):")
        for eq_id, ex_ids in sorted(missing_equipment.items()):
            decl = declared_new_equipment.get(eq_id, {})
            log(f"  - '{eq_id}' wird gebraucht von: {', '.join(ex_ids)}"
                + (f" (deklariert: {decl.get('name_de', '?')})" if decl else ""))
        if eq_service_missing:
            log("  Hinweis: add_equipment-Service fehlt auf Ziel — Integration aktualisieren (HACS), dann Import erneut ausführen.")
        else:
            log("  Anlegen: HA → Einstellungen → Geräte & Dienste → HAGym → Konfigurieren → add_equipment")
    if not args.dry_run:
        log(f"Import abgeschlossen: {ok_count} Übungen ok, {fail_count} Fehler.")
    else:
        log(f"Dry-Run: {ok_count} Übungen würden importiert, {fail_count} Fehler.")
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
