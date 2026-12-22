/* HAGym • Muscle Body Map
 * Lovelace resource, no dependencies. The parent may set embedded and focusUserId.
 * HA provides all metrics. The renderer never infers laterality or recovery.
 */
(() => {
  "use strict";
  const TAG = "hagym-muscle-map-card";
  if (customElements.get(TAG)) return;

  const periods = {last_7_days:7, last_14_days:14, last_28_days:28, last_12_weeks:84};
  const titles = {frequency:"Trainingstage", volume:"Gewichtetes Volumen", sets:"Sätze",
                  recency:"Zuletzt trainiert", strength:"Kraftentwicklung"};
  const labels = {
    chest:"Brust", shoulders:"Schultern", traps:"Trapezmuskel", biceps:"Bizeps",
    triceps:"Trizeps", forearms:"Unterarme", abs:"Bauch", obliques:"Seitlicher Bauch",
    core:"Rumpf", abductors:"Abduktoren", adductors:"Adduktoren", quadriceps:"Quadrizeps",
    calves:"Waden", glutes:"Gesäß", hamstrings:"Beinbeuger", lats:"Latissimus",
    erector_spinae:"Rückenstrecker", rhomboids:"Rautenmuskel", back:"Rücken"
  };
  const roles = {primary:"Primär", secondary:"Sekundär", stabilizer:"Stabilisierend"};
  const attr = (obj,key) => obj && Object.hasOwn(obj,key) ? obj[key] : undefined;
  const esc = x => String(x ?? "").replace(/[&<>"']/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const num = v => (typeof v==="number" || (typeof v==="string" && v.trim())) && Number.isFinite(+v) ? +v : null;
  const fmt = (v,unit="") => num(v)==null ? "–" : num(v).toLocaleString("de-DE",{maximumFractionDigits:1})+unit;
  const trendLabel = v => num(v)==null ? "Noch kein Krafttrend" :
    (num(v)>0?"+":"")+num(v).toLocaleString("de-DE",{minimumFractionDigits:1,maximumFractionDigits:1})+" %";
  const TREND_REASON_LABELS = {
    insufficient_days: "kein Trend — noch zu wenige Trainingstage (min. 6)",
    insufficient_span: "kein Trend — Spanne noch < 28 Tage",
    no_data: "kein Trend — keine Daten"
  };
  const confidenceChip = c => num(c)==null ? "" :
    `<span class="conf ${num(c)>=0.6?"high":num(c)>=0.35?"mid":"low"}" title="Sicherheit des Trends">${num(c)>=0.6?"sicher":num(c)>=0.35?"mittel":"unsicher"} · ${Math.round(num(c)*100)} %</span>`;
  const trendDetail = pr => num(pr?.trend_pct)==null
    ? `<span class="muted">${esc(TREND_REASON_LABELS[pr?.trend_reason] || "kein Trend")}</span>`
    : `<strong>${trendLabel(pr.trend_pct)}</strong> ${confidenceChip(pr?.trend_confidence)}`;
  const ratioText = pr => num(pr?.ratio)==null ? "–" :
    `${num(pr.ratio).toLocaleString("de-DE",{maximumFractionDigits:2})}× KG${pr.ratio_basis==="secondary_fallback"?' <span class="muted">(sekundär)</span>':""}`;
  const e1rmText = pr => num(pr?.e1rm_current)==null ? "–" : fmt(pr.e1rm_current, " kg");
  const ago = v => num(v)==null ? "Keine Zeitangabe" : +v<=0 ? "Heute" : +v===1 ? "Gestern" : "Vor "+fmt(v)+" Tagen";
  const dateLabel = value => String(value||"").slice(0,10).replace(/^(\d{4})-(\d{2})-(\d{2})$/, "$3.$2.$1");
  const relative = mode => mode==="recency" || mode==="strength";
  const palette = dark => dark ?
    ["#46565e","#38715f","#389b72","#56c991","#97edac"] :
    ["#cdd7db","#b6e8cd","#6dce9b","#21a974","#007351"];
  // Absolute cutoffs from the supplied card. Swatches and text share thresholds.
  function scale(mode, key, dark) {
    const colors = palette(dark);
    if (mode==="strength") return {colors:["#e69947",colors[1],colors[4]], ticks:["Fallend","Stabil","Steigend"]};
    if (mode==="recency") return {colors,ticks:["> 14 T.","8–14","3–7","1–2","Heute"]};
    const [a,b,c] = mode==="volume" ? [150,500,1500] : mode==="sets" ? [6,13,21] :
      [0.15,0.35,0.6].map(n=>Math.ceil(n*periods[key]));
    const range = (low,high) => low===high ? fmt(low) : fmt(low)+"–"+fmt(high);
    return {colors,cuts:[a,b,c], ticks:mode==="volume" ? ["0","< 150","ab 150","ab 500","ab 1.500"] :
      ["0",range(1,a-1),range(a,b-1),range(b,c-1),fmt(c)+"+"]};
  }
  function reading(mode,key,activity,progress,grade) {
    const p = activity?.periods?.[key];
    const v = num(({frequency:p?.training_days,sets:p?.sets,volume:p?.weighted_volume,
                    recency:activity?.days_since_last,strength:progress?.trend_pct})[mode]);
    if (v===null || (mode!=="strength" && v<0)) return {label:"Keine Daten", index:-1};
    if (mode==="strength") return {label:trendLabel(v),index:v>=2?2:v> -2?1:0};
    if (mode==="recency") return {label:ago(v),index:v===0?4:v<=2?3:v<=7?2:v<=14?1:0};
    const unit = mode==="frequency" ? (v===1?" Tag":" Tage") : mode==="volume"?" kg":v===1?" Satz":" Sätze";
    return {label:fmt(v,unit),index:v===0?0:1+grade.cuts.filter(c=>v>=c).length};
  }
  // Original SVG geometry in local coordinates: sagittal plane x=0, head to toe y=0…616.
  // Pairs share both the data key and the focus state. Lines are non-interactive.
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
  const neutralFront = `M0 74 Q8 73 17 61 M6 98 Q10 83 16 72
    M1 304 L11 291 M21 410 Q24 428 37 430 Q45 424 47 408
    M25 442 Q29 448 33 448 M37 452 Q44 500 41 545
    M36 568 L34 590 M49 577 L56 596 M37 608 L37 603 M46 610 L45 605
    M109 270 Q114 277 113 284 M117 275 L126 282`;
  const neutralBack = `M0 67 Q13 67 18 61 M0 71 L0 83
    M0 272 L0 304 M29 417 Q33 428 44 435 M48 415 Q39 428 33 440
    M31 510 Q41 534 38 573 M49 520 L46 575 M34 586 Q42 579 51 587
    M109 270 L111 287 M116 268 L120 286 M120 267 L127 283`;

  // [region name, sensor key, contours, optional ornament]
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
  const LEVEL_LABELS = {1:"Einsteiger",2:"Novize",3:"Fortgeschritten",4:"Stark",5:"Elite"};
  const BOUNDARY_PCT = {2:20,3:40,4:70,5:90};
  const round05 = v => Math.round(v*2)/2;
  function buildPath(b) {
    if (!b || num(b.e1rm_kg)==null || num(b.e1rm_kg)<=0) return [];
    const current = num(b.e1rm_kg), milestone = num(b.next_goal_weight_kg);
    if (milestone==null || milestone<=current) return [{kind:"start",kg:current}];
    const factor = Math.pow(milestone/current, 1/5);
    const nodes = [{kind:"start",kg:current}];
    for (let i=1;i<=4;i++) nodes.push({kind:"zwischen",kg:round05(current*Math.pow(factor,i))});
    nodes.push({kind:"meilenstein",kg:milestone,level:b.next_level});
    return nodes;
  }
  function levelsSection(user) {
    const levels = user?.levels;
    if (!levels || !levels.size) return "";
    const blocks = [...levels.values()].sort((a,b) => String(a.exercise_name||a.pattern).localeCompare(String(b.exercise_name||b.pattern), "de")).map(b => {
      const nodes = buildPath(b);
      const ladder = nodes.map((n,i) => `
        <div class="node ${n.kind}${n.kind==="zwischen"&&i===1?" next":""}">
          <span class="dot${n.kind==="meilenstein"?" trophy":""}">${n.kind==="meilenstein"?"🏆":""}</span>
          <span class="kg">${fmt(n.kg)} kg</span>
          <span class="cap">${n.kind==="start"?"heute":n.kind==="zwischen"&&i===1?"nächstes Ziel":n.kind==="meilenstein"?`Level ${n.level}`:""}</span>
        </div>${i<nodes.length-1?'<span class="link"></span>':""}`).join("");
      const facts = [];
      if (num(b.ratio)!=null) facts.push(`Dein e1RM ist heute ${fmt(b.ratio)}× dein Körpergewicht.`);
      for (const f of Array.isArray(b.history_funfacts)?b.history_funfacts:[]) if (f) facts.push(f);
      if (b.next_level!=null && BOUNDARY_PCT[b.next_level]!=null)
        facts.push(`Meilenstein Level ${b.next_level}: dann stärker als ${BOUNDARY_PCT[b.next_level]}% des Referenz-Publikums.`);
      return `<div class="levelblock">
        <div class="lhead"><strong>${esc(b.exercise_name||b.pattern)}</strong>
          <span class="badge">Level ${b.level ?? "–"} · ${esc(b.level_label||LEVEL_LABELS[b.level]||"")}</span>
          <span class="muted">e1RM ${fmt(b.e1rm_kg, " kg")} · ${fmt(b.ratio)}× KG · ${fmt(b.percentile)} Perz.</span></div>
        <div class="ladder">${ladder}</div>
        ${facts.map(f=>`<p class="fact">🎯 ${esc(f)}</p>`).join("")}
      </div>`;
    }).join("");
    return `<details class="levels"><summary>💪 Stärke-Level &amp; Auto-Ziele ${arrow}</summary>
      <p class="note">JSAMS-2024-Normen (n=809.986 Wettkampf-Lifts) als ehrlicher Hintergrund — dein Ziel ist dein eigener Fortschritt.</p>${blocks}</details>`;
  }
  function diagram(isFront,model) {
    const regions = isFront ? front : back;
    const side = isFront ? "front" : "back";
    const view = isFront ? "Vorderseite" : "Rückseite";
    const {dark,selected,items,grade} = model;
    const edge = dark ? "#819297" : "#abbec2";
    const seam = dark ? "#202d33" : "#fbfdfc";
    const base = dark ? "#38464d" : "#e4ecee";
    const ink = dark ? "#d2f8f6" : "#143d45";
    const paths = [1,-1].map((sign,i) => {
      const blocks = regions.map(([id,group,d,detail]) => {
        const {name,index,label} = items.get(group);
        const fill = grade.colors[index] || 'url(#missing-'+side+')';
        const chosen = group===selected;
        const attrs = 'data-group="'+group+'" data-region="'+id+'_'+((isFront!==!!i)?'left':'right')+'"';
        return `<g ${attrs} class="region${chosen?" selected":""}" tabindex="${i?-1:0}" role="button"
            aria-label="${esc(name)} · ${esc(label)}" aria-pressed="${chosen}">
          <title>${esc(name)} · ${esc(label)}</title>
          <path class="muscle" d="${d}" fill="${fill}" stroke="${chosen?ink:seam}" stroke-width="${chosen?3.2:1.55}"/>
          ${index>0? `<path d="${d}" fill="url(#light-${side})" pointer-events="none"/>`:""}
          ${detail && index>0?`<path d="${detail}" stroke="#fff" stroke-width="1.45" fill="none" opacity=".27" pointer-events="none"/>`:""}
        </g>`;
      }).join("");
      return `<g transform="scale(${sign} 1)">
        <path d="${contour} L-0.45 304 L-0.45 5 Z" fill="${base}"/>
        <path d="${contour}" fill="none" stroke="${edge}" stroke-width="1.35"/>
        <path d="${isFront?neutralFront:neutralBack}" stroke="${edge}" stroke-width="1.25" fill="none"/>
        ${blocks}
      </g>`;
    }).join("");
    return `<svg xmlns="http://www.w3.org/2000/svg" class="body-svg" viewBox="-150 0 300 628"
         stroke-linejoin="round" stroke-linecap="round" role="group" aria-label="${view}">
      <defs>
        <linearGradient id="light-${side}" x1="0" x2="0.9" y1="0" y2="1">
          <stop stop-color="#fff" stop-opacity=".16"/><stop offset=".5" stop-color="#fff" stop-opacity="0"/>
          <stop offset="1" stop-color="#06392b" stop-opacity=".13"/>
        </linearGradient>
        <pattern id="missing-${side}" patternUnits="userSpaceOnUse" width="9" height="9">
          <rect width="9" height="9" fill="${base}"/>
          <path d="M0 9L9 0" stroke="${edge}" stroke-width="2"/>
        </pattern>
        <radialGradient id="floor-${side}"><stop stop-color="#547d79" stop-opacity=".22"/>
          <stop offset="1" stop-color="#547d79" stop-opacity="0"/></radialGradient>
      </defs>
      <ellipse cx="0" cy="612" rx="104" ry="13" fill="url(#floor-${side})"/>
      ${paths}</svg>`;
  }

  const icon = path => `<svg width="20" height="20" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.9" aria-hidden="true">
    <path d="${path}"/></svg>`;
  const arrow = icon("M6 9l6 6 6-6");
  const pulse = icon("M2 12h5l3-9 4 18 3-9h5");
  const calendar = icon("M4 5h16v16H4z M4 10h16 M8 3v4 M16 3v4");
  const clock = icon("M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M12 7v5l3 2");
  function picker(id,label,choices,current) {
    return `<label class="picker ${id}"><select id="${id}" aria-label="${label}">
      ${choices.map(([key,name]) => `<option value="${esc(key)}"${current===key?" selected":""}>${esc(name)}</option>`).join("")}
    </select>${arrow}</label>`;
  }
  function details(model) {
    const {selected,items,grade,key,mode} = model;
    const item = items.get(selected);
    if (!item) return "";
    const {activity:a,progress:pr,index} = item;
    const p = a?.periods?.[key];
    const role = Array.isArray(a?.roles) ? a.roles.map(r=>esc(attr(roles,r)||r)).join(" · ") : "";
    const exercises = Array.isArray(p?.top_exercises) ? p.top_exercises.filter(Boolean) : [];
    const date = dateLabel(a?.last_trained);
    const last = num(a?.days_since_last)!=null ? ago(a.days_since_last) : date || "Keine Zeitangabe";
    const choices = [...items].map(([k,v])=>[k,v.name]).sort((a,b)=>a[1].localeCompare(b[1],"de"));
    return `<div class="detail">
      <div class="row"><i class="dot" style="background:${grade.colors[index]||"var(--muted)"}"></i>
        ${picker("group-select","Muskelgruppe wählen",choices,selected)}
        <span class="time" title="${esc(date)}">${clock}${esc(last)}</span>
      </div>
      ${relative(mode)?`<p class="note">${mode==="strength"?"Krafttrend · "+trendLabel(pr?.trend_pct):"Letztes Training · "+esc(date||last)} · Kennzahlen für ${periodLabel(key)}</p>`:""}
      <div class="stats" aria-live="polite">
        <div><b>${fmt(p?.training_days)}</b>Trainingstage</div>
        <div><b>${fmt(p?.sets)}</b>Sätze</div>
        <div><b>${fmt(p?.weighted_volume," kg")}</b>Gew. Volumen</div>
      </div>
      <div class="stats kraft" aria-live="polite">
        <div><b>${ratioText(pr)}</b>Ratio</div>
        <div><b>${e1rmText(pr)}</b>e1RM</div>
        <div class="trendcell"><b class="trendbig">${num(pr?.trend_pct)==null ? "–" : trendLabel(pr.trend_pct)}</b>${confidenceChip(pr?.trend_confidence)}</div>
      </div>
      <details><summary>Übungen &amp; Krafttrend ${arrow}</summary>
        ${exercises.map(t=>`<div class="line"><strong>${esc(t.name)}</strong>
          <span>${fmt(t.sets)} ${+t.sets===1?"Satz":"Sätze"} · ${fmt(t.weighted_volume," kg")}</span></div>`).join("")||
          '<p>Keine Übungsdetails für diesen Zeitraum.</p>'}
        ${date?`<div class="line">Zuletzt trainiert <strong>${esc(date)}</strong></div>`:""}
        ${role?`<div class="line">Beteiligung <strong>${role}</strong></div>`:""}
        <div class="line">Krafttrend der Historie ${trendDetail(pr)}</div>
        <div class="line">Ratio (e1RM ÷ Körpergewicht) <strong>${ratioText(pr)}</strong></div>
        <div class="line">e1RM aktuell <strong>${e1rmText(pr)}</strong></div>
        <p>Das Volumen ist nach Muskelbeteiligung gewichtet.</p>
        ${groupList(model)}
      </details>
    </div>`;
  }
  const periodLabel = key => periods[key]===84?"12 Wochen":periods[key]+" Tage";
  function buildModel(user,mode,key,selected,dark) {
    const grade = scale(mode,key,dark);
    const items = new Map();
    const extra = [];
    const ids = new Set([...Object.keys(labels),...Object.keys(user.activity),...Object.keys(user.progress)]);
    for (const id of ids) {
      const activity = attr(user.activity,id);
      const progress = attr(user.progress,id);
      const name = String(activity?.name || progress?.name || attr(labels,id) || id);
      items.set(id,{activity,progress,name,...reading(mode,key,activity,progress,grade)});
      if (!Object.hasOwn(labels,id)) extra.push(id);
    }
    if (!items.has(selected)) {
      selected = [...items].find(([,x])=> x.index>0)?.[0] ||
                 [...items].find(([,x])=> x.activity || x.progress)?.[0] || "chest";
    }
    return {user,grade,items,selected,mode,key,dark,extra};
  }
  function legend(model) {
    const {grade,mode,items} = model;
    const missing = [...items.values()].some(t=>t.index<0);
    return `<div class="legend" aria-label="Farbskala">
      ${grade.ticks.map((t,i)=>`<div><i style="background:${grade.colors[i]}"></i>${t}</div>`).join("")}
      ${missing?'<div><i class="empty"></i>k. A.</div>':""}
    </div>${mode==="volume"?'<p class="note">Gewichtetes Volumen in kg</p>':""}
    ${missing?'<p class="note">Schraffierte Flächen haben keine Daten.</p>':""}`;
  }
  function groupList(model) {
    const {items} = model;
    const rows = [...items.entries()]
      .filter(([,v]) => num(v.progress?.ratio)!=null || num(v.progress?.trend_pct)!=null)
      .sort((a,b) => (num(b[1].progress?.ratio) ?? -1) - (num(a[1].progress?.ratio) ?? -1))
      .map(([id,v]) => {
        const pr = v.progress;
        const t = num(pr?.trend_pct);
        return `<button type="button" class="grow${id===model.selected?" selected":""}" data-group="${esc(id)}">
          <span class="gname">${esc(v.name)}</span>
          <span class="gratio">${ratioText(pr)}</span>
          <span class="ge1rm">${e1rmText(pr)}</span>
          <span class="gtrend ${t==null?"muted":t>0?"up":t<0?"down":"flat"}">${t==null?"–":(t>0?"▲ ":t<0?"▼ ":"● ")+trendLabel(t)}</span>
        </button>`;
      }).join("");
    if (!rows) return "";
    return `<div class="grouplist"><h3>Alle Muskelgruppen</h3>
      <p class="note">Ratio = e1RM ÷ Körpergewicht · Klick wählt die Gruppe auf dem Körperbild</p>${rows}</div>`;
  }
  function view(model) {
    const {key,mode,items,extra} = model;
    const inactive = relative(mode);
    const modes = Object.entries(titles);
    return `<div class="tools">
      ${inactive?`<span class="scope">${calendar}${mode==="recency"?"Letzter Eintrag je Muskel":"Trend über die Historie"}</span>`:
      `<div class="period" role="group" aria-label="Zeitraum">
        ${Object.keys(periods).map(k=>`<button type="button" aria-pressed="${key===k}" data-period="${k}">${periodLabel(k)}</button>`).join("")}
      </div>`}
      ${picker("mode","Darstellung",modes,mode)}
    </div>
    <div class="bodies">
      <figure>${diagram(true,model)}<figcaption>Vorderseite</figcaption></figure>
      <figure>${diagram(false,model)}<figcaption>Rückseite</figcaption></figure>
    </div>
    ${legend(model)}
    ${details(model)}
    ${levelsSection(model.user)}
    ${extra.length?`<details class="other"><summary>Weitere Muskelgruppen (${extra.length}) ${arrow}</summary>
      ${extra.map(id=>`<button type="button" class="line" data-extra="${esc(id)}">${esc(items.get(id).name)}<strong>${esc(items.get(id).label)}</strong></button>`).join("")}</details>`:""}`;
  }

  class HAGymMuscleMapCard extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({mode:"open"});
      this._mode="frequency";
      this._period="last_28_days";
      this._config={};
      this._focusUserIdProp=null;
      this._focusUserId=null;
      this._selected=null;
      this._embedded=false;
      try { this._focusUserId=window.localStorage.getItem("hagym-muscle-map-focus"); } catch {}
      const root=this.shadowRoot;
      root.addEventListener("change",e=>{
        const el=e.target;
        if(el.id==="mode") this._mode=el.value;
        else if(el.id==="group-select") this._selected=el.value;
        else if(el.id==="profile") return this._selectUser(el.value);
        else return;
        this._render();
      });
      root.addEventListener("click",e=>{
        const el=e.target.closest("[data-group],[data-period],[data-extra]");
        if(!el) return;
        if(el.dataset.period) this._period=el.dataset.period;
        else this._selected=el.dataset.group||el.dataset.extra;
        this._render();
      });
      root.addEventListener("keydown",e=>{
        if(e.target.matches(".region") && (e.key==="Enter"||e.key===" ")) {
          e.preventDefault();
          this._selected=e.target.dataset.group;
          this._render();
        }
      });
    }
    set focusUserId(value) {this._focusUserIdProp=value?String(value):null;this._render();}
    get focusUserId() {return this._focusUserIdProp;}
    set embedded(value) {this._embedded=!!value;this._render();}
    get embedded() {return this._embedded;}
    setConfig(config) {this._config=config||{};this._render();}
    getCardSize() {return 14;}
    set hass(value) {this._hass=value;this._render();}
    get hass() {return this._hass;}
    _selectUser(id) {
      this._focusUserId=id;
      try {window.localStorage.setItem("hagym-muscle-map-focus",id);} catch {}
      this._render();
      if(this._hass.callService) Promise.resolve(this._hass.callService("ha_fitness","select_user",{user_id:id}))
        .catch(err=>console.warn("HAGym · Benutzerwechsel fehlgeschlagen",err));
    }
    _render() {
      if(!this._hass) return;
      const users=new Map(),progress=new Map(),levelsByUser=new Map(),sources=[];
      for(const [entityId,state] of Object.entries(this._hass.states||{})) {
        const a=state?.attributes;
        if(!a || (a.is_muscle_activity!==true && a.is_muscle_progress!==true && a.is_strength_level!==true)) continue;
        if(state.state==="unavailable") continue;
        const id=String(a.user_id||entityId);
        sources.push(state);
        if(a.is_muscle_activity===true) users.set(id,{id,name:String(a.user_name||id),activity:a.muscle_activity||{}});
        if(a.is_muscle_progress===true) progress.set(id,a.muscle_groups||{});
        if(a.is_strength_level===true) {
          if(!levelsByUser.has(id)) levelsByUser.set(id,new Map());
          levelsByUser.get(id).set(String(a.pattern||""), {
            pattern:String(a.pattern||""), exercise_name:a.exercise_name||a.pattern,
            level: Number.isFinite(+state.state)?+state.state:null,
            level_label:a.level_label, percentile:num(a.percentile), ratio:num(a.ratio),
            e1rm_kg:num(a.e1rm_kg), bodyweight_kg:num(a.bodyweight_kg),
            next_level:num(a.next_level), next_goal_weight_kg:num(a.next_goal_weight_kg),
            history_funfacts:Array.isArray(a.history_funfacts)?a.history_funfacts:[] });
        }
      }
      const list=[...users.values()].sort((a,b)=>a.name.localeCompare(b.name,"de"));
      // A pinned parent context can never fall back to another person's metrics.
      const user=this._focusUserIdProp ? users.get(this._focusUserIdProp) : users.get(this._focusUserId)||list[0];
      if(this._lastUser!==user?.id) {this._selected=null;this._lastUser=user?.id;}
      const dark=this._hass.themes?.darkMode ?? window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ?? false;
      const embedded=this.embedded||this._config.embedded===true;
      const signature=JSON.stringify([user?.id,this._selected,this._mode,this._period,dark,embedded,this._focusUserIdProp,this._config.title]);
      // Home Assistant replaces state objects. Ignore unrelated state updates.
      if(signature===this._key && sources.length===this._sources.length && sources.every((s,i)=>s===this._sources[i])) return;
      this._key=signature;
      this._sources=sources;
      const root=this.shadowRoot;
      const active=root.activeElement;
      const restore=active?.id ? "#"+active.id : active?.dataset.region ? '[data-region="'+active.dataset.region+'"]' :
        active?.dataset.period ? '[data-period="'+active.dataset.period+'"]' : null;
      const opened=this._openUser===user?.id && root.querySelector(".detail details")?.open;
      this._openUser=user?.id;
      const profile=embedded||!user?"":list.length>1&&!this._focusUserIdProp?
        picker("profile","Benutzer",list.map(u=>[u.id,u.name]),user.id):`<span class="user">${esc(user.name)}</span>`;
      const frame=embedded?"section":"ha-card";
      let body='<p class="notice">Für dieses Profil sind keine Muskelgruppendaten verfügbar.</p>';
      if(user) {
        user.progress=progress.get(user.id)||{};
        user.levels=levelsByUser.get(user.id)||new Map();
        if(Object.keys(user.activity).length||Object.keys(user.progress).length) {
          const model=buildModel(user,this._mode,this._period,this._selected,dark);
          this._selected=model.selected;
          body=view(model);
        }
      }
      root.innerHTML=`<style>${css}</style><${frame} class="frame ${dark?"dark":""}">
        <header><span class="pulse">${pulse}</span><h2>${esc(this._config.title||"Muskelaktivität")}</h2>${profile}</header>
        ${body}</${frame}>`;
      const more=root.querySelector(".detail details");
      if(opened&&more) more.open=true;
      if(restore) root.querySelector(restore)?.focus({preventScroll:true});
    }
  }
  const css = `
    :host{display:block;container-type:inline-size}
    *{box-sizing:border-box}
    .frame{
      --surface:var(--ha-card-background,var(--card-background-color,#fff));
      --fg:var(--primary-text-color,#182f32);--muted:var(--secondary-text-color,#586e74);
      --line:color-mix(in srgb,var(--fg) 12%,transparent);
      --soft:color-mix(in srgb,var(--fg) 5%,transparent);
      --green:#076e51;--mint:#e4f6ed;--panel:#f4f8f7;--outline:#068aaf;
      display:block;color:var(--fg);font-family:inherit;font-size:14px;line-height:1.4;
      font-variant-numeric:tabular-nums
    }
    .dark{
      --surface:var(--ha-card-background,var(--card-background-color,#192428));
      --fg:var(--primary-text-color,#f0f7f6);--muted:var(--secondary-text-color,#afc3c4);
      --green:#80e1b4;--mint:#21443c;--panel:#202e32;--outline:#5bdaf7;color-scheme:dark
    }
    ha-card{padding:22px;background:var(--surface)}
    section{margin-top:20px;border-top:1px solid var(--line);padding-top:16px}
    header,.row,.tools,.time,.scope,.line,summary,.legend,.stats,.bodies,.period,.pulse{display:flex;align-items:center}
    header{gap:11px;flex-wrap:wrap}
    h2{font-size:21px;letter-spacing:-.55px;line-height:1.25;margin:0;font-weight:700;overflow-wrap:anywhere}
    section h2{font-size:17px}
    .pulse{background:var(--mint);color:var(--green);border-radius:11px;justify-content:center;width:34px;height:34px}
    .user,.profile{margin-left:auto;max-width:45%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted);font-weight:550;font-size:13px}
    .picker{display:inline-flex;align-items:center;position:relative;min-width:0}
    .picker svg{position:absolute;right:9px;pointer-events:none;width:15px;height:15px}
    select,button{font:inherit;color:inherit;background:transparent;cursor:pointer;border:none;touch-action:manipulation}
    select{appearance:none;-webkit-appearance:none;padding:0 30px 0 11px;text-overflow:ellipsis;width:100%;height:38px;border-radius:10px;font-weight:600}
    option{background:var(--surface);color:var(--fg)}
    .tools{gap:12px;justify-content:space-between;margin:18px 0 16px}
    .mode{border:1px solid var(--line);font-size:13px;border-radius:11px;width:36%;min-width:190px}
    .period{flex:1;background:var(--soft);border-radius:11px;padding:3px;gap:2px}
    .period button{flex:1 0 auto;padding:0 6px;border-radius:8px;color:var(--muted);height:34px;white-space:nowrap;font-size:13px;font-weight:550}
    .period button[aria-pressed=true]{color:white;background:#087957;font-weight:650;box-shadow:0 1px 3px #00332526}
    .period button[aria-pressed=false]:hover,.other button:hover{background:var(--line)}
    .scope,.time{gap:6px;color:var(--muted);font-size:13px}
    .scope svg,.time svg{height:16px;width:16px;flex:none}
    .bodies{gap:4%;justify-content:center;padding:8px 0 0}
    figure{margin:0;width:46%;max-width:202px;text-align:center}
    .body-svg{width:100%;display:block;overflow:visible}
    figcaption{font-size:13px;color:var(--muted);font-weight:550;margin-top:3px}
    .region{cursor:pointer;outline:none}
    .region:focus-visible .muscle,.region:hover .muscle{stroke:var(--outline);stroke-width:3.8}
    button:focus-visible,select:focus-visible,summary:focus-visible{outline:2px solid var(--outline);outline-offset:1px}
    .legend{gap:4px;margin:18px auto 0;max-width:438px}
    .legend div{flex:1;text-align:center;font-size:12px;color:var(--muted)}
    .legend i{display:block;height:7px;border-radius:4px;margin-bottom:6px}
    .empty{background:repeating-linear-gradient(135deg,var(--line) 0 4px,var(--muted) 4px 5px)}
    .note,.notice{font-size:12px;color:var(--muted);margin:7px 0 2px;text-align:center}
    .notice{font-size:14px;padding:28px 8px}
    .detail{background:var(--panel);padding:11px 18px 0;margin-top:18px;border-radius:16px}
    .dot{width:11px;height:11px;border-radius:50%;flex:none}
    .group-select{flex:1;margin-right:10px;max-width:64%}
    .group-select select{font-size:17px;letter-spacing:-.25px;font-weight:700;padding-left:9px}
    .time{margin-left:auto;white-space:nowrap}
    .stats{margin:10px 0 16px}
    .stats div{min-width:0;flex:1;color:var(--muted);text-align:center;font-size:12px}
    .stats div+div{border-left:1px solid var(--line)}
    b{display:block;font-size:23px;line-height:1.25;color:var(--fg);font-weight:650;letter-spacing:-.55px;margin-bottom:3px;overflow-wrap:anywhere}
    details{border-top:1px solid var(--line);color:var(--muted);font-size:13px}
    details[open]{padding-bottom:10px}
    .line,summary{justify-content:space-between;gap:6px}
    summary{list-style:none;cursor:pointer;min-height:44px;color:var(--green);font-weight:600}
    summary::-webkit-details-marker{display:none}
    summary svg{width:16px}
    [open]>summary svg{transform:rotate(180deg)}
    .line{padding:5px 0;flex-wrap:wrap;overflow-wrap:anywhere;width:100%}
    strong{color:var(--fg)}
    .other{margin-top:16px}
    .kraft{border-top:1px solid var(--line);padding-top:10px;margin-top:0}
    .trendcell b.trendbig{font-size:23px}
    .conf{display:inline-block;font-size:11px;font-weight:600;padding:1px 7px;border-radius:8px;margin-left:6px}
    .conf.high{background:#d9f3e3;color:#076e51}.conf.mid{background:#fdf3d7;color:#7a5c00}.conf.low{background:#fde3e0;color:#8a2d22}
    .dark .conf.high{background:#21443c;color:#80e1b4}.dark .conf.mid{background:#4a3d14;color:#f2d27a}.dark .conf.low{background:#4d241d;color:#f2a596}
    .grouplist{margin-top:18px;border-top:1px solid var(--line);padding-top:14px}
    .grouplist h3{margin:0 0 4px;font-size:16px}
    .grow{display:flex;align-items:center;gap:10px;width:100%;padding:9px 10px;border-radius:10px;text-align:left}
    .grow:hover{background:var(--soft)}
    .grow.selected{background:var(--mint);outline:1px solid var(--line)}
    .grow .gname{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .grow .gratio,.grow .ge1rm{color:var(--muted);font-size:13px;white-space:nowrap}
    .grow .gtrend{font-weight:650;white-space:nowrap}
    .grow .gtrend.up{color:#1a8f5f}.grow .gtrend.down{color:#c0392b}.grow .gtrend.flat{color:var(--muted)}
    .dark .grow .gtrend.up{color:#80e1b4}.dark .grow .gtrend.down{color:#f2a596}
    .levels{margin-top:18px;border-top:1px solid var(--line);padding-top:8px}
    .levels summary{min-height:44px}
    .levelblock{border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin:10px 0;background:var(--panel)}
    .lhead{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;margin-bottom:10px}
    .badge{background:#d8c3b2;color:#4a3428;border-radius:8px;padding:2px 8px;font-size:12px;font-weight:650}
    .dark .badge{background:#5a4632;color:#f0dcc8}
    .ladder{display:flex;align-items:flex-start;justify-content:space-between;gap:2px}
    .node{display:flex;flex-direction:column;align-items:center;text-align:center;min-width:0;flex:none}
    .node .dot{width:34px;height:34px;border-radius:50%;border:2px dashed var(--line);display:flex;align-items:center;justify-content:center;background:var(--surface)}
    .node.start .dot{border-style:solid;background:var(--muted);border-color:var(--muted)}
    .node.next .dot{background:#b98a6b;border-color:#b98a6b}
    .node.meilenstein .dot{background:#3f6b8a;border-color:#3f6b8a}
    .node .kg{font-size:12.5px;font-weight:650;margin-top:5px}
    .node .cap{font-size:11px;color:var(--muted)}
    .ladder .link{flex:1;height:2px;background:var(--line);margin-top:17px;min-width:8px}
    .fact{background:var(--soft);border-radius:10px;padding:7px 11px;font-size:12.5px;margin:7px 0 0}
    @container(max-width:540px){
      ha-card{padding:15px}
      .tools{flex-wrap:wrap;gap:7px;margin:13px 0}
      .period,.mode,.scope{width:100%;flex-basis:100%}
      .scope{justify-content:center;min-height:28px}
      .mode{min-width:0}
      .mode select{text-align:center;text-align-last:center;padding-left:25px}
      .legend{gap:3px;margin-top:13px}
      .legend div,.stats div{font-size:11px}
      .detail{padding:8px 11px 0;margin-top:14px}
      b{font-size:clamp(16px,5.3cqw,22px)}
      .stats div:last-child{flex:1.2}
      .time{font-size:12px}
      .bodies{padding-top:0}
      header{gap:8px}
      h2{font-size:18px}
      .user,.profile{max-width:35%;font-size:12px}
    }
    @container(max-width:360px){
      ha-card{padding:10px}
      .period button{font-size:12px;padding:0 3px}
      .group-select select{font-size:14px}
      .group-select{margin-right:2px}
      .time svg{display:none}
      .legend div{font-size:10px}
      .stats div{font-size:10.5px}
      .user,.profile{max-width:100%}
    }
  `;
  customElements.define(TAG,HAGymMuscleMapCard);
  window.customCards=window.customCards||[];
  if (!window.customCards.some(card=>card.type===TAG)) window.customCards.push({
    type:TAG,name:"HAGym Muscle Body Map",description:"Muskelaktivität im Zeitverlauf"
  });
})();
