# Muscle Body Map — Design (P1 Bestandsaufnahme)

Arbeitstitel: **Muscle Body Map** · Card: `custom:hagym-muscle-map-card`
Feature-Branch: `jarvis/muscle-body-map` · Stand: 22.12.2026

## Ziel

Dem Client sichtbar machen, welche Muskelgruppen er im gewählten Zeitraum
trainiert hat, wie häufig/kräftig und wo Lücken sind. Motivation durch
intuitive Visualisierung realer Daten. Kein neuer Datenspeicher, keine neue
Taxonomie — Wiederverwendung der bestehenden Muskelgruppen-Architektur.

## Bestandsaufnahme (verifiziert am Code, main @ d2eafa7)

| Baustein | Befund |
|---|---|
| Muskelgruppen-Katalog | 19 Defaults in `const.py:DEFAULT_MUSCLE_GROUPS` (`chest`, `back`, `shoulders`, `biceps`, `triceps`, `forearms`, `quadriceps`, `hamstrings`, `glutes`, `calves`, `core`, `abs`, `obliques`, `erector_spinae`, `traps`, `lats`, `rhomboids`, `adductors`, `abductors`), Tabellen `muscle_groups` + `exercise_muscle_groups` (M:N, `role`, `weight_factor`, Summe = 1.0 ± 0.001). |
| Volumen-Formel | `weighted_volume = set_logs.volume * exercise_muscle_groups.weight_factor` (`docs/MUSCLE_GROUPS.md`). Persistiert: `volume = weight * reps * (2 wenn double_count)`, Warmup = 0, `weight` ist bereits effektive Last (Phase 3a.2). `_get_user_sets` liefert **kein** `volume`-Feld → `muscle_activity.py` rechnet aus weight/reps/double_count nach (identische Formel, dokumentiert). |
| Rollen | `primary` (60 %), `secondary` (30 %), `stabilizer` (10 %) Default-Anteile. |
| Fortschritt | `muscle_progress.py:build_user_muscle_progress` (Ratio e1RM/KG + Theil-Sen-Trend, 28-d-Fenster, Gates 6 Tage/28 d) → Pro-User-Sensor `is_muscle_progress`, Bundle in Attribut `muscle_groups`. |
| Coordinator | `_refresh_user_statistics()` lädt pro Lane bereits `all_sets` + enabled-gefilterte `muscle_map` + `group_names` — Aktivitäts-Aggregate kosten **keine** zusätzliche Query. |
| Frontend | `hagym-card-utils.js`: PERIOD_KEYS inkl. `last_7_days`, `last_30_days`, `last_12_weeks` — **kein** `last_14_days`/`last_28_days` (Card definiert Zeiträume lokal). Motivationskarte: User-Chips, `select_user`, localStorage-Fokus, Shadow DOM. |
| Sensor-Muster | Pro-User-Sensoren erben `_HAFitnessSensorBase` (Listener + device_info), Discovery per Flag-Attribut (`is_muscle_progress`, `is_load_status`). |

## Entscheidungen (Lucas, 22.12.2026)

1. **SVG:** eigene, regionsgetrennte Vorder-/Rückansicht im Repo (keine
   Lizenzlast, keine Build-Kette). Library-Vendor (`@emmorts/body-muscles`,
   Apache-2.0) nur als Plan B. `muscle-svg` liefert keine SVGs im Repo
   (Pipeline-only, `out/` gitignored) — verworfen.
2. **Backend:** neuer Pro-User-Sensor `is_muscle_activity`, alle 4 Zeiträume
   (7/14/28/84 Tage) voraggregiert. Kein Service-Roundtrip, keine Migration.
   Kraft-Modus nutzt das bestehende `muscle_progress`-Bundle (28 d, periodunabhängig,
   im UI gekennzeichnet).
3. **Zählregeln:** Trainingstage + Roh-Satzanzahl nur über Rollen
   `primary` + `secondary` (Stabilisatoren nur im Detailpanel). Gewichtetes
   Volumen über **alle** Rollen (bestehende Formel, keine Doppelzählung).
   Gewichtetes Volumen ≠ physiologische Muskelbelastung (Hinweis in der Card).

## Backend-Design

`custom_components/ha_fitness/muscle_activity.py` (pure functions):

```python
build_user_muscle_activity(
    user_sets, muscle_map, *, exercise_names=None, group_names=None,
    now=None, double_count_by_exercise=None, all_group_ids=None,
) -> {muscle_group_id: {
    "muscle_group_id", "name",
    "last_trained": "YYYY-MM-DD" | None,      # gesamte Historie
    "days_since_last": int | None,
    "periods": {"last_7_days": {...}, "last_14_days": {...},
                "last_28_days": {...}, "last_12_weeks": {...}},
}}
# Perioden-Bundle: {"training_days", "sets", "weighted_volume",
#                   "top_exercises": [{"exercise_id","name","weighted_volume","sets"}] (max 3)}
```

- Zeitraumgrenze: `created_at >= now - timedelta(days=N)` (UTC, wie muscle_progress).
- Trainingstage: distinct Kalendertage (UTC) mit ≥1 Satz, Rolle primary/secondary.
- Sätze: Roh-Zeilenanzahl (primary/secondary). Volumen: alle Rollen.
- Warmup-Sätze (`set_type == "warmup"`): Volumen 0 (wie Persistenz), zählen
  aber als Satz/Tag (wie `muscle_progress.recent_count`).
- `metric_type != "strength"` wird übersprungen (Cardio hat keine belastbare
  Muskelzuordnung).
- `all_group_ids` (enabled Gruppen) → Gruppen ohne Daten erscheinen mit
  Null-Werten (keine Vermischung „keine Daten" vs. „nicht trainiert").
- Legacy: `role` fehlt → `"secondary"` (wie muscle_progress); `weight_factor`
  fehlt/ungültig → 0.0; Legacy-Gewichte > 1.0 werden **nicht** geclampd
  (bestehende Normalisierungslogik respektieren — nur muscle_progress clampd).

Wiring: `_refresh_user_statistics` → `stats["muscle_activity"]` (daneben zu
`muscle_progress`), Getter `get_user_muscle_activity()`, Sensor
`HAFitnessUserMuscleActivitySensor` (`is_muscle_activity`, State = Anzahl
Gruppen mit Daten im 28-d-Fenster).

## SVG-Mapping (P2, umgesetzt)

SVG-Regionen sind links/rechts gespiegelt (`chest_left`, `chest_right`, …);
HAGym hat keine Lateralität → beide Seiten erhalten denselben Wert.
Jede HAGym-Gruppe → Liste von Region-IDs (Quelle:
`hagym-muscle-map-card.js`, `FRONT_REGIONS`/`BACK_REGIONS`):

| HAGym-Gruppe | Region-IDs |
|---|---|
| chest | chest_left, chest_right |
| back | back_mid_left, back_mid_right |
| shoulders | deltoid_front_left/right, deltoid_post_left/right |
| biceps | biceps_left, biceps_right |
| triceps | triceps_left, triceps_right |
| forearms | forearms_left/right, forearms_back_left/right |
| quadriceps | quadriceps_left, quadriceps_right |
| hamstrings | hamstrings_left, hamstrings_right |
| glutes | glutes_left, glutes_right |
| calves | calves_front_left/right, calves_left/right |
| core | core |
| abs | abs |
| obliques | obliques_left, obliques_right |
| erector_spinae | erector_spinae |
| traps | traps_front, traps_back |
| lats | latissimus_left, latissimus_right |
| rhomboids | rhomboids_left, rhomboids_right |
| adductors | adductors_left, adductors_right |
| abductors | abductors_left, abductors_right |

Anmerkungen: `calves_front` = Tibialis (Vorderansicht), `calves` =
Gastrocnemius/Soleus (Rückansicht). `glutes` nur Rückansicht (anatomisch
korrekt). Nicht abbildbare Gruppen erscheinen in der Ergänzungsliste.
Herkunft: eigene Vektorgrafik (MIT, Repo) — linke Körperhälfte als Pfade
in `<defs>`, rechte Seite per gespiegeltem `<use>` (Proportionen garantiert).

## Farbgrenzen (absolut, kein relatives Ranking)

- Häufigkeit: Anteil der Trainingstage am Zeitraum — 0 / <15 % / <35 % /
  <60 % / ≥60 % → Grau / hell / mittel / höher / dunkelgrün.
- Volumen: gewichtetes Volumen — 0 / <150 / <500 / <1500 / ≥1500 kg.
- Sätze: 0 / 1–5 / 6–12 / 13–20 / >20.
- Zuletzt trainiert: heute / 1–2 d / 3–7 d / 8–14 d / >14 d / keine Daten.
- Kraftentwicklung (28-d-Trend aus `muscle_progress`): Datenlage dünn
  (grau) / abnehmend < −2 % (Orange) / stabil −2…+2 % / steigend ≥ +2 %.
  Dünne Daten werden nie als Abnahme dargestellt.

## Card (P4)

`hagym-muscle-map-card.js`: Überschrift „Muskelaktivität", Zeitraumwahl
(7/14/28/84, Default 28), Modus (Häufigkeit / Volumen / Sätze / Zuletzt
trainiert / Kraftentwicklung), Vorder- + Rückansicht nebeneinander,
Legende (Grau → Dunkelgrün, absolute Grenzen, kein Relativ-Ranking),
Detailpanel + Dropdown-Alternative, User-Chips wie Motivationskarte.
Modi lesen: Aktivität aus `is_muscle_activity`, Kraft aus `is_muscle_progress`.
Einbettung in die Motivationskarte (P5) über das registrierte Custom-Element.

## Nicht-Ziele / Blocker

- Keine Datenbankmigration, keine neue Taxonomie, kein separates MCP.
- Kraft-Modus ist periodunabhängig (28-d-Trend); falls später periodenscharf
  nötig → eigenes Arbeitspaket.
- Nicht anatomisch abbildbare Gruppen (z. B. benutzerdefinierte) erscheinen
  in einer Ergänzungsliste unter der Map.
