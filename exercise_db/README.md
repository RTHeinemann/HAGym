# HAGym Übungsdatenbank (exercise_db)

Die **kanonische, versionierte Quelle** für den Übungs-Katalog der HAGym-Integration.

```
exercise_db/
└── exercises.yaml   ← DATABASE: Übungen, Muskel-Mappings, Equipment-Deklaration
../scripts/
└── import_exercise_db.py   ← Importer (YAML → HA-Instanz, idempotent)
```

## Import

```bash
cd ~/projects/HAGym/repo

# 1) Prüfen (schreibt nichts)
python3 scripts/import_exercise_db.py --dry-run

# 2) DEV importieren (Standard-Ziel: http://192.168.178.21:9123,
#    Token aus ../runtime/secrets/ha-dev-token.txt)
python3 scripts/import_exercise_db.py

# 3) PROD (NUR mit ausdrücklicher Freigabe von Lucas!)
python3 scripts/import_exercise_db.py \
  --base-url http://192.168.178.2:8123 \
  --token-file <pfad-zum-prod-token>
```

Der Import ist **idempotent** (Upsert über `ha_fitness.add_exercise`):
bekannte IDs werden aktualisiert, neue angelegt. Muskel-Zuordnungen
(`assign_muscle_group_to_exercise`) werden pro Übung gesetzt.

## Chargen ergänzen (z. B. Rücken-Übungen von einer anderen Seite)

1. Quelle beschaffen (web_fetch), Übungen destillieren.
2. In `exercises.yaml` unter `exercises:` anhängen (Template unten in der Datei).
3. `meta.sources` um eine Quelle erweitern.
4. `--dry-run` → DEV-Import → gegen DEV verifizieren → (nach Freigabe) PROD.

## Feld-Schema (pro Übung)

| Feld | Pflicht | Bedeutung |
|---|---|---|
| `id` | ja | stabiler Slug (klein, Unterstriche) — **unveränderlich**, Historie hängt daran |
| `name_de` / `name_en` | ja | Anzeigename(n) |
| `metric_type` | nein | strength (Default) \| bodyweight \| duration \| distance \| cardio \| hold \| custom |
| `muscle_group` | nein | primäre Gruppe (Legacy-Einzelfeld) |
| `equipment` / `equipment_id` | nein | Label + Katalog-ID des Equipment |
| `muscles` | nein | Liste `{group, role, weight_factor}`; role = primary/secondary/stabilizer |
| `sort_order` | nein | Reihenfolge in der Übungsauswahl |
| `source` / `notes` | nein | Provenienz (wird nicht importiert) |

## Equipment-Fallstricke

- **`add_equipment`-Service (seit 18.12.2026):** Der Importer legt Equipment aus
  dem `equipment:`-Abschnitt der DB bei Bedarf selbst an. Auf Ziel-Instanzen
  ohne den Service-Commit (z. B. PROD vor HACS-Update) → Warnung + UI-Hinweis.
- **Entity-Namen variieren pro Instanz** (LIVE nutzt `hafitness_*`, DEV `hagym_*`)
  — Importer probiert beide Varianten.
- Equipment-IDs sind wie Übungs-IDs stabil; der Import ist ein Upsert — die DB ist
  die Wahrheit, manuelle UI-Änderungen werden beim nächsten Import überschrieben.
- `szstange` existiert nur auf LIVE (Lucas-Anlage) und wird von keiner DB-Übung
  referenziert — daher nicht in der DB deklariert.

## Abgrenzung

- `examples/exercise_metadata.yaml` + `packages/fitness_metadata.yaml` im Repo-Root
  sind **Legacy-Beispiele** aus der YAML-Ära (vor der SQLite-Umstellung) — nicht
  die Quelle der Wahrheit. Diese DB hier ist es.
- Produktions-Regeln (DEV/PROD-Trennung) siehe `~/projects/HAGym/AGENTS.md`.
