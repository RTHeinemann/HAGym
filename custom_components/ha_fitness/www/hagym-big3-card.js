(() => {
  // hagym-big3-card — Die Big 3 (Kniebeuge, Bankdrücken, Kreuzheben).
  // Design: Lucas-Mockup 22.12.2026 (big3-beispiel.html):
  //   Figur (primär/sekundär hervorgehoben) -> EIN Kreisdiagramm (Ring)
  //   bis zum nächsten Level (5 Abschnitte, nicht erreichte grau) ->
  //   Ziel-Text zentriert -> Muskel-Chips -> Fact-Dots (erfüllt/nicht
  //   erfüllt, Hover = voller Funfact-Text).
  // Daten: HAFitnessUserStrengthLevelSensor (is_strength_level) inkl.
  // history_stats. Kein Backend-Change ausser dem additiven history_stats.
  const TAG = "hagym-big3-card";
  const VERSION = "1.0.0";
  const FOCUS_STORAGE_KEY = "hagym.big3.focusUser";

  const esc = (value) => String(value ?? "")
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const fmtDe = (v, decimals = 1) =>
    Number(v).toLocaleString("de-DE", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  const round05 = (v) => Math.round(v * 2) / 2;

  // Geometrie 1:1 aus hagym-muscle-map-card.js (ChatGPT-Version, 22.12.).
  const contour = `M0 5
    C17 5 25 15 25 35 Q30 32 27 44 Q26 50 23 50
    Q22 57 18 62 L19 75 C22 84 41 87 56 93
    C74 94 82 109 83 126 Q85 133 84 140
    Q92 153 94 179 L97 190 Q107 197 111 219 L120 258
    Q122 266 130 272 L141 285 Q145 290 140 291 Q137 292 130 285
    L132 304 Q132 310 128 307 L126 294 L126 313 Q124 318 121 314
    L120 296 L119 315 Q117 320 114 315 L113 295 L111 309 Q109 313 107 309
    L107 291 Q105 284 108 272 L107 262 L87 224 Q79 211 78 196
    Q68 184 65 168 L60 149 Q58 167 53 182 L46 206
    Q44 214 48 229 L54 256 C59 285 69 319 64 354
    Q63 372 55 394 Q50 407 52 423 Q51 432 52 440
    C56 462 64 473 57 512 L51 551 L52 570 Q56 577 55 587
    L68 602 Q72 610 66 611 L37 611 Q30 611 31 604
    L31 587 Q27 582 31 573 L32 552 Q30 531 20 507
    Q12 488 17 467 L20 444 Q14 424 16 407
    C17 389 6 367 5 332 L1 305 L0 304`;
  const front = [
    ["traps_front","traps",`M18 77 Q26 86 52 93 Q45 94 38 100 L24 97Z`],
    ["deltoid_front","shoulders",`M39 99 C62 86 83 104 82 136 Q74 135 62 126 C55 118 58 105 39 99Z`,
      "M55 99 Q71 101 78 127"],
    ["chest","chest",`M2 118 C2 104 9 101 23 101 C43 100 51 108 55 119
       L60 131 C51 131 48 152 29 154 C18 155 8 153 3 149 Q1 139 2 118Z`,
      "M9 112 Q25 105 45 116 M7 147 Q28 157 45 139"],
    ["biceps","biceps",`M61 132 C75 136 89 152 86 186 Q82 190 74 181
       Q63 166 61 132Z M77 136 Q91 141 93 183 L89 185 Q89 154 77 136Z`,
      "M67 145 Q78 154 81 177"],
    ["forearms","forearms",`M89 188 Q96 185 103 199 Q111 212 118 258 L113 259
      Q108 233 94 215 Q88 205 89 188Z M85 192 Q77 197 86 218 L107 259 L110 258
      Q104 234 95 221 Q86 207 85 192Z`,"M96 197 Q106 218 112 243"],
    ["abs","abs",`M3 158 Q12 156 23 160 Q27 165 26 181
      Q22 185 3 181Z M3 185 Q16 187 26 185 L25 206 Q21 209 3 206Z
      M3 210 Q18 213 25 210 L24 231 Q21 235 3 232Z`],
    ["core","core",`M3 236 Q15 239 24 235 Q24 262 15 280 L4 291 Q1 263 3 236Z`],
    ["obliques","obliques",`M29 158 Q48 154 56 139 L52 161 L31 174Z
      M31 178 L51 166 L48 180 L30 193Z M30 197 L47 185 L44 200 L29 213Z
      M29 217 L43 205 Q42 220 47 233 L29 251Z`],
    ["abductors","abductors",`M48 240 Q56 267 59 294 L49 277 L42 252Z`],
    ["adductors","adductors",`M38 255 Q31 270 6 299 Q5 316 13 348
      Q16 318 29 298Z M39 266 Q36 291 27 311 L16 359 Q13 329 39 266Z`],
    ["quadriceps","quadriceps",`M43 266 C49 297 55 337 37 386 Q31 401 27 374
       C22 345 34 301 43 266Z M52 286 Q71 317 59 371
       Q55 391 43 403 Q40 398 42 384 Q56 344 52 286Z
       M22 337 C21 378 33 384 30 401 Q26 415 18 404 Q13 374 22 337Z`,
       "M41 295 Q29 350 34 374 M60 320 Q63 360 49 383"],
    ["calves_front","calves",`M21 446 Q25 454 31 467 Q40 485 31 522
       Q11 497 21 446Z M50 448 Q63 475 53 518 L48 563 L45 552 Q51 492 50 448Z`]
  ];
  const back = [
    ["traps_back","traps",`M2 73 L15 69 Q18 84 49 94 Q34 99 24 115
      L3 162Z`,"M7 84 L7 139 M11 90 L29 99"],
    ["deltoid_post","shoulders",`M34 105 Q48 89 65 99 Q82 107 82 139
      Q71 135 58 120 Q47 110 34 105Z`,"M52 100 Q71 106 76 129"],
    ["triceps","triceps",`M60 126 Q77 136 80 157 L84 185 Q77 186 70 171
      Q63 157 60 126Z M78 138 Q94 149 93 184 L88 187 Q84 151 78 138Z`,
      "M68 142 Q73 152 75 171"],
    ["forearms_back","forearms",`M93 190 Q106 196 111 230 L117 258 L112 257
      Q104 224 95 213Z M89 192 Q86 201 82 201 Q84 215 107 257
      Q102 233 92 213Z`,"M99 201 Q104 217 107 229"],
    ["rhomboids","rhomboids",`M30 109 Q43 111 57 127 Q48 137 20 132Z`],
    ["back_mid","back",`M18 136 Q36 142 58 132 L56 146 Q32 159 11 151Z`],
    ["latissimus","lats",`M9 155 Q33 163 56 150 C54 177 40 195 30 224
      Q21 198 7 183 Q4 170 9 155Z`,"M14 163 Q28 170 47 162 M39 177 L30 208"],
    ["obliques_back","obliques",`M44 195 Q39 215 47 235 L32 229Z`],
    ["erector_spinae","erector_spinae",`M3 185 Q14 195 23 217 Q28 230 21 238
      L4 256Z`,"M8 201 L10 239"],
    ["abductors_back","abductors",`M24 243 L31 233 Q48 235 51 256 Q40 246 24 243Z`],
    ["glutes","glutes",`M3 264 Q17 238 41 252 Q57 259 56 284 C54 313 14 309 5 301
      Q0 293 3 264Z`,"M8 294 Q25 309 47 291"],
    ["adductors_back","adductors",`M5 306 L17 311 Q19 331 13 356 Q6 347 5 306Z`],
    ["hamstrings","hamstrings",`M21 311 Q36 311 44 307 Q25 349 25 409
      Q13 384 16 360 Q22 334 21 311Z M49 304 L57 295
      C67 338 62 372 48 410 Q48 384 39 364 Q35 332 49 304Z
      M33 349 Q35 370 44 393 L33 415 Q26 396 33 349Z`,
      "M53 316 Q45 340 51 381 M25 324 Q26 338 20 368"],
    ["calves","calves",`M32 435 Q41 449 38 488 Q36 509 25 513
      Q12 498 19 467 Q24 445 32 435Z M46 435 Q58 463 58 486 Q58 506 47 515
      Q39 496 42 473Z M27 518 Q34 513 36 508 L35 551Z M48 520 L55 509 L48 555Z`,
      "M28 451 Q16 480 25 499"]
  ];

  const EXERCISES = {
    squat: {
      name: "Kniebeuge", view: "front",
      primary: ["quadriceps"], secondary: ["adductors"],
      chips: [["Quadrizeps", "primär"], ["Gesäß", "primär"], ["Beinbeuger", "sekundär"], ["Adduktoren", "sekundär"]],
    },
    bench_press: {
      name: "Bankdrücken", view: "front",
      primary: ["chest"], secondary: ["shoulders"],
      chips: [["Brust", "primär"], ["Trizeps", "primär"], ["Schultern", "sekundär"]],
    },
    deadlift: {
      name: "Kreuzheben", view: "back",
      primary: ["erector_spinae", "hamstrings", "glutes"], secondary: ["lats", "traps"],
      chips: [["Rückenstrecker", "primär"], ["Beinbeuger", "primär"], ["Gesäß", "primär"], ["Latissimus", "sekundär"], ["Trapezmuskel", "sekundär"]],
    },
  };
  const PATTERN_ORDER = ["squat", "bench_press", "deadlift"];
  const LEVEL_EDGE_PCT = { 2: 20, 3: 40, 4: 70, 5: 90 };
  const RING_PALETTE = ["#a8cdc4", "#6db69e", "#3da17e", "#007351", "#3f6b8a"];
  const FACT_EMOJIS = ["⚖️", "📈", "🏆", "🎯"];

  const collectLevelData = (hass) => {
    const users = new Map();
    const ensureUser = (userId, userName) => {
      const key = String(userId);
      if (!users.has(key)) {
        users.set(key, { userId: key, userName: userName || key, named: !!userName, patterns: new Map() });
      } else if (userName && !users.get(key).named) {
        users.get(key).userName = userName; users.get(key).named = true;
      }
      return users.get(key);
    };
    Object.entries(hass?.states || {}).forEach(([entityId, stateObj]) => {
      const attrs = stateObj?.attributes || {};
      if (attrs.is_strength_level !== true || attrs.user_id == null || attrs.user_id === "") return;
      const pattern = String(attrs.pattern || "");
      if (!EXERCISES[pattern]) return;
      const user = ensureUser(attrs.user_id, attrs.user_name);
      const rawState = String(stateObj?.state ?? "");
      const level = /^\d+$/.test(rawState) ? Number(rawState) : null;
      user.patterns.set(pattern, {
        pattern, level: level >= 1 && level <= 5 ? level : null,
        ratio: num(attrs.ratio), e1rmKg: num(attrs.e1rm_kg),
        nextLevel: num(attrs.next_level), nextGoalWeightKg: num(attrs.next_goal_weight_kg),
        historyFunfacts: Array.isArray(attrs.history_funfacts) ? attrs.history_funfacts.map(String) : [],
        historyStats: attrs.history_stats && typeof attrs.history_stats === "object" ? attrs.history_stats : {},
      });
    });
    return users;
  };

  const buildPath = (current, goal) => {
    if (current == null || goal == null || goal <= current) return null;
    const factor = Math.pow(goal / current, 1 / 5);
    const nodes = [current];
    for (let i = 1; i < 5; i++) nodes.push(round05(current * Math.pow(factor, i)));
    nodes.push(goal);
    return nodes;
  };

  const figureSvg = (ex) => {
    const regions = ex.view === "front" ? front : back;
    const side = (sign) => {
      let inner = `<path class="base" d="${contour} L-0.45 304 L-0.45 5 Z"/><path class="edge" d="${contour}" fill="none" stroke-width="1.35"/>`;
      for (const r of regions) {
        const cls = r[1] && ex.primary.includes(r[1]) ? "pri" : ex.secondary.includes(r[1]) ? "sec" : "oth";
        inner += `<path class="muscle ${cls}" d="${r[2]}" stroke-width="1.55"/>`;
        if (r[3] && cls !== "oth") inner += `<path d="${r[3]}" class="orn" stroke-width="1.45" fill="none"/>`;
      }
      return `<g transform="scale(${sign} 1)">${inner}</g>`;
    };
    return `<svg viewBox="-150 0 300 628" class="fig" stroke-linejoin="round" stroke-linecap="round" aria-label="${esc(ex.name)}">${side(1)}${side(-1)}</svg>`;
  };

  const ringSvg = (current, goal, baseline) => {
    // Ring misst Fortschritt vom ERSTEN Trainingstag (first_e1rm) bis zum
    // naechsten Level-Ziel: erreichte Abschnitte faerben sich ein. Fallback
    // ohne Historie: Pfad ab aktuellem e1RM (alle grau = Start).
    let nodes = baseline != null ? buildPath(baseline, goal) : null;
    if (!nodes) nodes = buildPath(current, goal);
    const C = 2 * Math.PI * 44, GAP = 3.0, SEG = (C - 5 * GAP) / 5;
    let slices = `<circle class="track" cx="52" cy="52" r="44"/>`;
    for (let i = 0; i < 5; i++) {
      const from = nodes ? nodes[i] : null, to = nodes ? nodes[i + 1] : null;
      const reached = nodes != null && current >= to;
      const tip = nodes
        ? `Abschnitt ${i + 1}: ${fmtDe(from)} → ${fmtDe(to)} kg | Zielwert: ${fmtDe(to)} kg | ${reached ? "erfüllt" : `Noch +${fmtDe(to - current)} kg ab heute`} | ${fmtDe(goal - to)} kg bis Meilenstein (${fmtDe(goal)} kg)`
        : `Abschnitt ${i + 1} — noch kein Ziel (Profil + e1RM nötig).`;
      slices += `<circle class="ring-slice${reached ? "" : " unreached"}" cx="52" cy="52" r="44" `
        + `stroke="${reached ? RING_PALETTE[i] : "#ccd7da"}" stroke-dasharray="${SEG.toFixed(2)} ${(C - SEG).toFixed(2)}" `
        + `stroke-dashoffset="${(-i * (SEG + GAP)).toFixed(2)}" transform="rotate(-90 52 52)" tabindex="0" data-tip="${esc(tip)}"></circle>`;
    }
    const center = current != null
      ? `<text x="52" y="50" text-anchor="middle" font-size="20" font-weight="700">${fmtDe(current)}</text><text x="52" y="66" text-anchor="middle" font-size="11">kg e1RM</text>`
      : `<text x="52" y="56" text-anchor="middle" font-size="20" font-weight="700">–</text>`;
    return `<svg class="ring" viewBox="0 0 104 104" aria-hidden="true">${slices}${center}</svg>`;
  };

  const goalText = (current, goal) => {
    if (goal == null) return "Kein Ziel gesetzt";
    if (current == null) return `Ziel ${fmtDe(goal)} kg`;
    return `Ziel ${fmtDe(goal)} kg · noch +${fmtDe(goal - current)} kg`;
  };

  const findFact = (facts, needle) => {
    const hit = facts.find((f) => f.includes(needle));
    return hit ? hit.replace(/^\S+\s/, "") : "";
  };

  const factDots = (p) => {
    const stats = p.historyStats || {};
    const pct = num(stats.since_start_pct);
    const dots = [
      {
        ok: p.ratio != null && p.ratio >= 1,
        tip: p.ratio != null ? `e1RM ist ${fmtDe(p.ratio)}× dein Körpergewicht.` : "Noch keine Ratio-Daten (Körpergewicht fehlt?).",
      },
      {
        ok: pct != null && pct >= 0,
        tip: findFact(p.historyFunfacts, "Trainingstag") || (pct != null
          ? (pct >= 0 ? `e1RM +${fmtDe(Math.abs(pct))} % seit deinem ersten Trainingstag.`
                      : `aktuell ${fmtDe(Math.abs(pct))} % unter deinem ersten Trainingstag.`)
          : "Noch keine Historie (mind. 2 Trainingstage nötig)."),
      },
      {
        ok: stats.has_pb === true,
        tip: findFact(p.historyFunfacts, "schwerste Serie") || "Noch keine schwere Serie geloggt.",
      },
      {
        ok: p.level != null && p.level >= 5,
        tip: p.level != null && p.level >= 5 ? "Elite — kein höheres Level mehr."
          : p.nextLevel != null ? `Meilenstein Level ${p.nextLevel}: dann stärker als ${LEVEL_EDGE_PCT[p.nextLevel] ?? "?"}% des Referenz-Publikums.`
          : "Kein nächstes Level definiert.",
      },
    ];
    return `<div class="fact-dots" aria-label="Funfact-Status">`
      + dots.map((d, i) => `<button type="button" class="fact-dot ${d.ok ? "ok" : "no"}" data-tip="${esc(d.tip)}" aria-label="Funfact ${d.ok ? "erfüllt" : "noch nicht erfüllt"}: ${esc(d.tip)}">${FACT_EMOJIS[i]}</button>`).join("")
      + `<div class="fact-dots-tip" role="tooltip"></div></div>`;
  };

  const exerciseCard = (pattern, data) => {
    const ex = EXERCISES[pattern];
    const badge = data?.level != null ? `<span class="badge">Level ${data.level}</span>` : "";
    const chips = ex.chips.map(([name, role]) => `<span class="chip ${role}">${esc(name)} <em>${esc(role)}</em></span>`).join("");
    return `<article class="excard">
      <div class="lhead"><h3>${esc(ex.name)}</h3>${badge}</div>
      <div class="figwrap">${figureSvg(ex)}
        <p class="viewlabel">${ex.view === "front" ? "Vorderseite" : "Rückseite"}</p>
        <div class="ringrow"><div class="ringwrap">${ringSvg(data?.e1rmKg ?? null, data?.nextGoalWeightKg ?? null, num(data?.historyStats?.first_e1rm))}<div class="ring-tip" role="tooltip"></div></div>
        <p class="goal-text"><b>${esc(goalText(data?.e1rmKg ?? null, data?.nextGoalWeightKg ?? null))}</b></p></div>
      </div>
      <div class="chips">${chips}</div>
      ${data ? factDots(data) : ""}
    </article>`;
  };

  class HagymBig3Card extends HTMLElement {
    constructor() { super(); this.attachShadow({ mode: "open" }); this._focusUserId = null; }
    setConfig(config) { this._config = config || {}; this._render(); }
    set hass(value) { this._hass = value; this._render(); }
    static getStubConfig() { return {}; }
    getCardSize() { return 6; }

    _render() {
      if (!this._hass || !this.shadowRoot) return;
      let users = collectLevelData(this._hass);
      const ownId = this._hass?.user?.id ? String(this._hass.user.id) : null;
      if (ownId && users.has(ownId)) users = new Map([[ownId, users.get(ownId)]]);
      let focusId = this._focusUserId;
      if (!focusId || !users.has(focusId)) {
        let best = null, bestCount = -1;
        for (const [id, user] of users) {
          const count = Array.from(user.patterns.values()).filter((p) => p.level != null).length;
          if (count > bestCount) { bestCount = count; best = id; }
        }
        focusId = best;
        if (focusId) {
          try { localStorage.setItem(FOCUS_STORAGE_KEY, focusId); } catch { /* ignore */ }
        }
      }
      const user = focusId ? users.get(focusId) : null;
      const chips = users.size > 1
        ? `<div class="user-chips">${Array.from(users.values()).map((u) =>
            `<button type="button" class="user-chip${u.userId === focusId ? " active" : ""}" data-user="${esc(u.userId)}">${esc(u.userName)}</button>`).join("")}</div>`
        : "";
      const body = !user
        ? `<p class="empty">Noch keine Stärke-Level-Daten. Profil (Geschlecht + Geburtsjahr) und erste Sätze mit Körpergewicht nötig.</p>`
        : `<div class="grid">${PATTERN_ORDER.map((pattern) => exerciseCard(pattern, user.patterns.get(pattern) ?? null)).join("")}</div>`;
      this.shadowRoot.innerHTML = `<ha-card header="Die Big 3"><style>
        .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px;padding:16px}
        .user-chips{display:flex;gap:8px;flex-wrap:wrap;padding:12px 16px 0}
        .user-chip{font:inherit;border:1px solid var(--divider-color,#cbd8da);background:var(--card-background-color,#fff);color:inherit;border-radius:999px;padding:5px 12px;cursor:pointer}
        .user-chip.active{background:var(--primary-color,#007351);color:#fff;border-color:var(--primary-color,#007351)}
        .empty{padding:16px;color:var(--secondary-text-color,#586e74)}
        .excard{background:var(--card-background-color,#fff);border-radius:22px;box-shadow:0 8px 36px rgba(19,50,57,.05),0 0 0 1px rgba(23,42,48,.06);padding:18px;display:flex;flex-direction:column;gap:12px}
        .lhead{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}.lhead h3{margin:0;font-size:19px}
        .badge{background:#d8c3b2;color:#4a3428;border-radius:8px;padding:2px 8px;font-size:12px;font-weight:650}
        .figwrap{width:150px;margin:0 auto;flex:none;text-align:center}
        .fig{width:100%;display:block}.fig .base{fill:#e4ecee}.fig .edge{stroke:#abbec2}
        .fig .muscle{stroke:#fbfdfc}.fig .pri{fill:#007351}.fig .sec{fill:#21a974}.fig .oth{fill:#e4ecee}
        .fig .orn{stroke:#fff;opacity:.27}
        .viewlabel{font-size:12px;color:var(--secondary-text-color,#586e74);margin:4px 0 0}
        .ringrow{display:flex;flex-direction:column;align-items:center;gap:6px;margin-top:10px}
        .ringwrap{position:relative;flex:none;width:104px;height:104px}
        .ring{width:104px;height:104px;display:block;overflow:visible}
        .ring .track{fill:none;stroke:var(--divider-color,#e6eeee);stroke-width:12}
        .ring .ring-slice{fill:none;stroke-width:12;cursor:pointer;transition:stroke-width .15s ease,opacity .15s ease;outline:none}
        .ring .ring-slice:hover,.ring .ring-slice:focus{stroke-width:15;opacity:.85}
        .ring-tip{position:absolute;top:calc(100% + 8px);left:0;transform:none;width:210px;background:#193032;color:#e1f4ec;border-radius:12px;padding:9px 11px;font-size:12.5px;line-height:1.45;text-align:left;box-shadow:0 8px 24px rgba(0,0,0,.2);opacity:0;pointer-events:none;transition:opacity .15s ease;z-index:6}
        .ringwrap:hover .ring-tip,.ringwrap:focus-within .ring-tip,.ringwrap.show-tip .ring-tip{opacity:1}
        .goal-text{text-align:center;margin:0}
        .chips{display:flex;flex-wrap:wrap;gap:6px}
        .chip{font-size:12px;border-radius:8px;padding:3px 8px;background:#e4f6ed}
        .chip em{font-style:normal;opacity:.7}.chip.sekundär{background:#eef3f4}
        .fact-dots{display:flex;gap:8px;margin-top:10px;position:relative}
        .fact-dot{width:34px;height:34px;border-radius:50%;border:2px solid #cbd8da;background:#fff;font-size:16px;display:flex;align-items:center;justify-content:center;cursor:pointer;padding:0;transition:transform .12s ease}
        .fact-dot:hover,.fact-dot:focus{transform:scale(1.12);outline:none}
        .fact-dot.ok{border-color:#007351;background:#e4f6ed}
        .fact-dot.no{border-style:dashed;color:#8aa0a3;background:#f2f5f5;opacity:.8}
        .fact-dots-tip{position:absolute;bottom:calc(100% + 8px);left:0;width:min(320px,82vw);background:#193032;color:#e1f4ec;border-radius:12px;padding:9px 11px;font-size:12.5px;line-height:1.45;text-align:left;box-shadow:0 8px 24px rgba(0,0,0,.2);opacity:0;pointer-events:none;transition:opacity .15s ease;z-index:6}
        .fact-dots:hover .fact-dots-tip,.fact-dots:focus-within .fact-dots-tip,.fact-dots.show-tip .fact-dots-tip{opacity:1}
        @media (prefers-color-scheme: dark) {
          .fig .base{fill:#38464d}.fig .oth{fill:#38464d}.fig .edge{stroke:#819297}
          .fig .muscle{stroke:#202d33}.fig .pri{fill:#56c991}.fig .sec{fill:#389b72}
          .chip{background:#21443c}.chip.sekundär{background:#202e32}
          .fact-dot{background:#192428;border-color:#3d4d54}.fact-dot.ok{background:#21443c;border-color:#56c991}.fact-dot.no{background:#202e32}
        }
      </style>${chips}${body}</ha-card>`;
      // Tooltip-Handler (Ring-Segmente + Fact-Dots)
      const bindTips = (containerSelector, sliceSelector) => {
        this.shadowRoot.querySelectorAll(containerSelector).forEach((wrap) => {
          const tip = wrap.querySelector(".ring-tip, .fact-dots-tip");
          if (!tip) return;
          const show = (el) => { tip.innerHTML = el.dataset.tip.split(" | ").join("<br>"); wrap.classList.add("show-tip"); };
          wrap.querySelectorAll(sliceSelector).forEach((s) => {
            s.addEventListener("mouseover", () => show(s));
            s.addEventListener("focus", () => show(s));
            s.addEventListener("click", (e) => { e.stopPropagation(); show(s); });
          });
          const first = wrap.querySelector(sliceSelector);
          if (first) tip.innerHTML = first.dataset.tip.split(" | ").join("<br>");
          wrap.addEventListener("mouseleave", () => wrap.classList.remove("show-tip"));
        });
      };
      bindTips(".ringwrap", ".ring-slice");
      bindTips(".fact-dots", ".fact-dot");
      this.shadowRoot.querySelectorAll(".user-chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          this._focusUserId = btn.dataset.user;
          try { localStorage.setItem(FOCUS_STORAGE_KEY, this._focusUserId); } catch { /* ignore */ }
          this._render();
        });
      });
    }
  }
  customElements.define(TAG, HagymBig3Card);
})();
