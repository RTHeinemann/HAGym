# HAGym Übungsdatenbank (exercise_db)

Die **kanonische, versionierte Quelle** für den Übungs-Katalog der HAGym-Integration.

```
exercise_db/
└── exercises.yaml   ← DATABASE: Übungen, Muskel-Mappings, Equipment-Deklaration
../scripts/
└── import_exercise_db.py   ← Importer (YAML → HA-Instanz, idempotent)
```

## Datenmodell (M:N, seit db_version 2 — Lucas-Entscheidung 18./19.12.2026)

**Übung = schlankes Bewegungsmuster** (neutraler Name, z. B. „Schulterdrücken“).
**Equipment = eigene Dimension.** Eine Übung ist mit allen logisch passenden
Equipment verknüpft (M:N über `exercise_equipment` in der Integration). Es gibt
**keine** Equipment-Varianten-Übungen („Bizepscurls mit SZ-Stange“ usw.) —
sonst fragmentieren Historie, PRs und Statistik über Varianten.

Die Equipment-Auswahl in der App filtert die logisch passenden Übungen; die
Historie einer Übung bleibt **eine** ID, Equipment wird pro Satz in
`set_logs.equipment_id` mitgeführt.

Auflösungs-Policy (single-value, z. B. save_set ohne Equipment-Angabe):
genau **eine** Verknüpfung → diese; **mehrere** → `None` (bewusst nicht raten;
geräuschvolle Warnung im Log); **keine** → Legacy-Spalten-Fallback.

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
(`assign_muscle_group_to_exercise`) werden pro Übung gesetzt. Die M:N-Equipment-
Verknüpfung reist als `equipment_ids`-Liste im `add_exercise`-Call mit; unbekannte
Equipment-IDs werden herausgefiltert und im Abschlussbericht gemeldet (der nächste
Import nach deren Anlage vervollständigt die Links).

## LIVE-Abgleich 19.12.2026 (db_version 3)

Lucas-Wunsch: LIVE und Repo sollen denselben Katalogstand haben. Gespiegelt aus
`sensor.hafitness_ubungskatalog` / `sensor.hafitness_equipment_katalog` (PROD,
19.12.2026):

- **14 Übungen ergänzt:** 7 Default-Seeds (bench_press, squat, deadlift, row,
  lat_pulldown, bicep_curl, tricep_pushdown — Muskel-Mappings aus const.py
  `DEFAULT_EXERCISE_MUSCLE_GROUP_MAP`) + 7 manuell angelegte (butterfly,
  leg_curls, leg_extensions, overhead_triceps_extension, plank, push_ups,
  reverse_butterfly). Quelle `live-sync` in `meta.sources`.
- **10 Equipment ergänzt** (bench_station, cable_tower, squat_rack,
  dumbbell_area, rowing_station, leg_curl_machine, leg_extension_machine,
  fitness_bands, no_equipment, szstange) → DB vollständig: 12 Equipment = LIVE.
- **Muskelgruppen:** LIVE = exakt `const.py DEFAULT_MUSCLE_GROUPS` (19 Stück) —
  nichts zu ergänzen, `muscle_groups: []` bleibt korrekt.
- Die 7 manuellen Übungen hatten `muscles: []` (LIVE-Mapping-Tabelle per API
  nicht einsehbar) — **19.12. nach Lucas-Auftrag nachgetragen** (s. Charge 2).
- Auffälligkeit (offen für Lucas): LIVE-Statistik zeigt `reverse_butterfly` als
  Top-Übung für **obliques** (8 Sätze) — physiologisch unplausibel, vermutlich
  UI-Vergreifen. Nicht gespiegelt.
- Legacy-Labels `legs` (squat, leg_curls, leg_extensions) und
  `posterior_chain` (deadlift) sind nur Label-Felder, keine echten
  Muskelgruppen-Katalogeinträge — gespiegelt wie auf LIVE.
- DEV-Import nach dem Abgleich verifiziert: 24/24 Übungen, 12 Equipment aktiv,
  M:N-Links korrekt (19.12.2026).

## Charge 2: Rücken / Beine-Po / Brust (19.12.2026, db_version 4)

Lucas-Auftrag 19.12.: „mach erstmal 1 und 3“ (zweite Charge destillieren +
Mappings der manuellen Übungen nachtragen). **38 Übungen gesamt.**

- **+14 neue Übungen:**
  - Rücken (5): pull_ups, shrugs, back_extension, pallof_press, farmers_walk
    (Quelle: myprotein-ruecken; shrugs = eigene Auswahl, Quelle `klassiker-eigene`)
  - Beine/Po (4): hip_thrust, side_lunges, glute_kickback, hip_abduction
    (Quelle: holdstrong-popo)
  - Brust (5): incline_press, dumbbell_fly, cable_crossover, dumbbell_pullover,
    dips (Quelle: holdstrong-brust)
- **Mappings der 7 manuellen Übungen nachgetragen** (butterfly, leg_curls,
  leg_extensions, overhead_triceps_extension, plank, push_ups,
  reverse_butterfly) — nach Standard-Bewegungsanalyse + const.py-Konvention
  (primary 1.0/0.8, secondary 0.5/0.4/0.35, stabilizer ≤0.3).
- Import 19.12.: DEV 38/38 ok; LIVE 38/38 ok, 102/102 Muskel-Mappings,
  M:N-Vollvergleich YAML↔LIVE identisch (10 Equipment-Einträge), Tests 173 passed.
- **Offene Equipment-Fragen an Lucas:** Klimmzugstange (pull_ups → squat_rack
  gemappt), Dips-Stangen (dips → squat_rack gemappt), Roman Chair
  (back_extension → no_equipment), Abduktoren-Gerät (hip_abduction →
  cable_tower), Brustpress-Gerät (nicht aufgenommen — Maschinelles Brustdrücken
  = bench_press-Variante). Bestehende Übungen bewusst NICHT angefasst
  (row/Bankdrücken-Erweiterung, cable_crossover↔butterfly-Konsolidierung: offene Fragen).

## Chargen ergänzen (z. B. Rücken-Übungen von einer anderen Seite)

1. Quelle beschaffen (web_fetch), Übungen destillieren.
2. In `exercises.yaml` unter `exercises:` anhängen (Template unten in der Datei).
3. `meta.sources` um eine Quelle erweitern.
4. `--dry-run` → DEV-Import → gegen DEV verifizieren → (nach Freigabe) PROD.

## Feld-Schema (pro Übung)

| Feld | Pflicht | Bedeutung |
|---|---|---|
| `id` | ja | stabiler Slug (klein, Unterstriche) — **unveränderlich**, Historie hängt daran |
| `name_de` / `name_en` | ja | Anzeigename(n) — **neutral, ohne Equipment-Bindung!** |
| `metric_type` | nein | strength (Default) \| bodyweight \| duration \| distance \| cardio \| hold \| custom |
| `muscle_group` | nein | primäre Gruppe (Legacy-Einzelfeld) |
| `equipment_ids` | nein | **M:N-Liste** von Equipment-Katalog-IDs, für die die Übung logisch passt (z. B. `[langhantel, dumbbell_area, kettlebell]`) |
| `enabled` | nein | `false` = im Katalog ausgeblendet (konsolidierte Varianten, z. B. `dumbbell_shoulder_press`) |
| `muscles` | nein | Liste `{group, role, weight_factor}`; role = primary/secondary/stabilizer |
| `sort_order` | nein | Reihenfolge in der Übungsauswahl |
| `source` / `notes` | nein | Provenienz (wird nicht importiert) |

Verknüpfungen **bestehender** Übungen nachträglich ändern (ohne DB-Import):
Service `ha_fitness.assign_exercise_equipment` (ersetzt die M:N-Links einer Übung;
unbekannte Referenzen werfen einen Fehler, leere Liste entfernt alle).

## Equipment-Fallstricke

- **`add_equipment`-Service (seit 18.12.2026):** Der Importer legt Equipment aus
  dem `equipment:`-Abschnitt der DB bei Bedarf selbst an. Auf Ziel-Instanzen
  ohne den Service-Commit (z. B. PROD vor HACS-Update) → Warnung + UI-Hinweis.
- **Entity-Namen variieren pro Instanz** (LIVE nutzt `hafitness_*`, DEV `hagym_*`)
  — Importer probiert beide Varianten.
- Equipment-IDs sind wie Übungs-IDs stabil; der Import ist ein Upsert — die DB ist
  die Wahrheit, manuelle UI-Änderungen werden beim nächsten Import überschrieben.
- `szstange` existierte nur auf LIVE (Lucas-Anlage) und war bis 19.12. nicht in
der DB deklariert — seit dem LIVE-Abgleich (db_version 3) ist es deklariert
(von keiner Übung referenziert; eine spätere Bizepscurls-Charge könnte es als
M:N-Link von `bicep_curl` bekommen).
- **Konsolidierte Varianten** (`dumbbell_shoulder_press`, `kettlebell_overhead_press`:
  `enabled: false`, IDs bleiben erhalten) sind seit 19.12.2026 in `shoulder_press`
  aufgesogen — deren `equipment_ids` sind leer, sie sind nicht mehr wählbar.

## Abgrenzung

- `examples/exercise_metadata.yaml` + `packages/fitness_metadata.yaml` im Repo-Root
  sind **Legacy-Beispiele** aus der YAML-Ära (vor der SQLite-Umstellung) — nicht
  die Quelle der Wahrheit. Diese DB hier ist es.
- Produktions-Regeln (DEV/PROD-Trennung) siehe `~/projects/HAGym/AGENTS.md`.

## Ausdauer (cardio) — ab db_version 5 (19.12.2026)

- 4 Cardio-Übungen: `crosstrainer`, `running` (Laufen/Joggen — EIN Muster,
  Intensität unterscheidet pro Satz), `cycling`, `swimming` — alle
  `metric_type: cardio`. Quelle: `lucas-ausdauer` (Lucas-Chat 19.12.).
- Mechanik: cardio-Load = Minuten × Intensitätsfaktor (low 0.8 / moderate 1.0 /
  hard 1.4 / very_hard 1.8, Default 1.0). **Dauer Pflicht**, Distanz optional
  (Pace min/km nur wenn Dauer UND Distanz geloggt). Keine muscles-Mappings
  (Ausdauer wird über Dauer/Distanz/HF statistiziert).
- Equipment: `crosstrainer` → [crosstrainer] (neuer Equipment-Eintrag,
  mdi:heart-pulse — mdi:treadmill existiert nicht in MDI); running/cycling/
  swimming → [no_equipment].
- Logging-Pfad: Service `ha_fitness.save_activity` (NICHT save_set — das
  verwirft nicht-strength-Übungen). Felder: duration_seconds, distance_m,
  calories, steps, avg/max_heart_rate, intensity, user_id-Lane.
