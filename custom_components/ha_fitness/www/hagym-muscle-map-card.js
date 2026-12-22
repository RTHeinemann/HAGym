/* hagym-muscle-map-card — Muscle Body Map (Lucas-Freigabe 22.12.2026).
 *
 * Anatomische Vorder-/Rückansicht, regionsweise eingefärbt aus den
 * periodischen Muskelgruppen-Aktivitäten (Sensor is_muscle_activity) und
 * der Kraftentwicklung (is_muscle_progress, 28-Tage-Trend).
 *
 * SVG: eigene, regionsgetrennte Vektorgrafik. Linke Körperhälfte als
 * Pfade in <defs>, rechte Seite per gespiegeltem <use> — identische
 * Proportionen garantiert. HAGym hat keine Lateralität, daher erhalten
 * beide Seiten denselben Wert. Lizenz: eigener Code (MIT, Repo).
 * Modi: frequency | volume | sets | recency | strength.
 * Farbgrenzen absolut (dokumentiert in docs/MUSCLE_BODY_MAP.md), kein
 * relatives Ranking. Keine Migration, keine eigene Progressionsformel.
 */
class HAGymMuscleMapCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = {};
    this._period = "last_28_days";
    this._mode = "frequency";
    this._selected = null;
    this._focusUserId = null;
    this._focusUserIdProp = null;
    this.embedded = false;
    try {
      this._focusUserId = window.localStorage?.getItem("hagym-muscle-map-focus") || null;
    } catch { /* localStorage blockiert — Fokus bleibt sessional */ }
  }

  // Eingebettet (z. B. in der Motivationskarte): Fokus kommt vom Eltern-Element.
  set focusUserId(value) {
    this._focusUserIdProp = value || null;
    this._render();
  }

  setConfig(config) {
    this._config = config || {};
  }

  getCardSize() { return 10; }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _users() {
    const users = new Map();
    for (const [entityId, state] of Object.entries(this._hass.states)) {
      const attrs = state.attributes || {};
      if (attrs.is_muscle_activity !== true) continue;
      const id = attrs.user_id || entityId;
      users.set(id, {
        userId: id,
        name: attrs.user_name || id,
        activity: attrs.muscle_activity || {},
      });
    }
    return [...users.values()].sort((a, b) => String(a.name).localeCompare(String(b.name), "de"));
  }

  _strengthFor(userId) {
    for (const state of Object.values(this._hass.states)) {
      const attrs = state.attributes || {};
      if (attrs.is_muscle_progress === true && attrs.user_id === userId) {
        return attrs.muscle_groups || {};
      }
    }
    return {};
  }

  _selectUser(userId) {
    if (userId === this._focusUserId) return;
    this._focusUserId = userId;
    this._selected = null;
    try { window.localStorage?.setItem("hagym-muscle-map-focus", userId); } catch { /* ignore */ }
    this._hass.callService("ha_fitness", "select_user", { user_id: userId })
      .catch((error) => console.warn("HAGym muscle map: select_user fehlgeschlagen", error));
    this._render();
  }

  /* ---- Farb-Logik (absolut, dokumentiert) ---- */
  _fillFor(groupId, bundle, periodKey, strengthBundle) {
    const gray = "var(--body-base, #9aa0a6)";
    const noData = "var(--body-base, #9aa0a6)";
    if (!bundle) return { fill: noData, label: "Keine Daten" };
    const period = (bundle.periods || {})[periodKey] || {};
    switch (this._mode) {
      case "frequency": {
        if (period.sets === 0 && !period.training_days) return { fill: gray, label: "Keine Aktivität" };
        const ratio = period.training_days / (PERIOD_DAYS[periodKey] || 28);
        if (ratio >= 0.6) return { fill: "#2e9e44", label: `${period.training_days} Trainingstage` };
        if (ratio >= 0.35) return { fill: "#6fbf63", label: `${period.training_days} Trainingstage` };
        if (ratio >= 0.15) return { fill: "#a8d8a0", label: `${period.training_days} Trainingstage` };
        return { fill: "#d7ecd4", label: `${period.training_days} Trainingstage` };
      }
      case "volume": {
        const v = period.weighted_volume || 0;
        if (v === 0) return { fill: gray, label: "Keine Aktivität" };
        if (v >= 1500) return { fill: "#2e9e44", label: `${fmtKg(v)} gewichtetes Volumen` };
        if (v >= 500) return { fill: "#6fbf63", label: `${fmtKg(v)} gewichtetes Volumen` };
        if (v >= 150) return { fill: "#a8d8a0", label: `${fmtKg(v)} gewichtetes Volumen` };
        return { fill: "#d7ecd4", label: `${fmtKg(v)} gewichtetes Volumen` };
      }
      case "sets": {
        const s = period.sets || 0;
        if (s === 0) return { fill: gray, label: "Keine Aktivität" };
        if (s > 20) return { fill: "#2e9e44", label: `${s} Sätze` };
        if (s >= 13) return { fill: "#6fbf63", label: `${s} Sätze` };
        if (s >= 6) return { fill: "#a8d8a0", label: `${s} Sätze` };
        return { fill: "#d7ecd4", label: `${s} Sätze` };
      }
      case "recency": {
        const days = bundle.days_since_last;
        if (days === null || days === undefined) return { fill: noData, label: "Keine Daten" };
        if (days <= 0) return { fill: "#2e9e44", label: "Heute trainiert" };
        if (days <= 2) return { fill: "#6fbf63", label: `Vor ${days} Tag${days === 1 ? "" : "en"}` };
        if (days <= 7) return { fill: "#a8d8a0", label: `Vor ${days} Tagen` };
        if (days <= 14) return { fill: "#d7ecd4", label: `Vor ${days} Tagen` };
        return { fill: gray, label: `Vor ${days} Tagen` };
      }
      case "strength": {
        const trend = strengthBundle?.trend_pct;
        if (trend === null || trend === undefined) return { fill: noData, label: "Datenlage dünn" };
        if (trend >= 2) return { fill: "#2e9e44", label: `Kraft +${trend.toFixed(1)} % (28 d)` };
        if (trend > -2) return { fill: "#a8d8a0", label: `Kraft stabil (${trend >= 0 ? "+" : ""}${trend.toFixed(1)} %)` };
        return { fill: "#d97706", label: `Kraft ${trend.toFixed(1)} % (28 d)` };
      }
      default: return { fill: gray, label: "" };
    }
  }

  _legend() {
    const items = [
      ["#9aa0a6", "Keine Aktivität"],
      ["#d7ecd4", "Geringe Aktivität"],
      ["#a8d8a0", "Moderate Aktivität"],
      ["#6fbf63", "Höhere Aktivität"],
      ["#2e9e44", "Hohe Aktivität"],
    ];
    if (this._mode === "strength") {
      return [
        ["#9aa0a6", "Datenlage dünn"],
        ["#d97706", "Abnehmend"],
        ["#a8d8a0", "Stabil"],
        ["#2e9e44", "Steigend"],
      ];
    }
    return items;
  }

  _svg(view) {
    const defs = view === "front" ? FRONT_DEFS : BACK_DEFS;
    const regions = view === "front" ? FRONT_REGIONS : BACK_REGIONS;
    const body = this._currentUser();
    const strength = body ? this._strengthFor(body.userId) : {};
    let uses = "";
    for (const region of regions) {
      const groupId = REGION_TO_GROUP[region.id];
      const bundle = body ? body.activity[groupId] : null;
      const { fill, label } = this._fillFor(groupId, bundle, this._period, strength[groupId]);
      const name = bundle?.name || groupId;
      const selected = this._selected === groupId ? " selected" : "";
      const transform = region.mirror ? ` transform="translate(200 0) scale(-1 1)"` : "";
      uses += `<use href="#${region.def}" class="region${selected}" data-region="${region.id}" data-group="${groupId}" tabindex="0" role="button" aria-label="${escapeHtml(name)}: ${escapeHtml(label)}" style="fill:${fill}"${transform}/>`;
    }
    return `<svg viewBox="0 0 200 440" class="body-svg" role="group" aria-label="${view === "front" ? "Vorderansicht" : "Rückansicht"}">
      <defs>${defs}</defs>
      <ellipse cx="100" cy="30" rx="17" ry="21" class="head"/>
      <path d="${SILHOUETTE}" class="silhouette"/>
      <g clip-path="url(#bodyClip-${view})">${uses}</g>
    </svg>`;
  }

  _currentUser() {
    const users = this._users();
    if (!users.length) return null;
    const focusId = this._focusUserIdProp || this._focusUserId;
    return users.find((u) => u.userId === focusId) || users[0];
  }

  _detailHtml(body) {
    if (!body) return `<p class="hint">Noch keine Benutzerdaten.</p>`;
    const bundle = body.activity[this._selected];
    if (!this._selected || !bundle) {
      return `<p class="hint">Tippe auf eine Muskelregion (oder wähle unten aus), um Details zu sehen.</p>`;
    }
    const period = (bundle.periods || {})[this._period] || {};
    const strength = this._strengthFor(body.userId)[this._selected];
    const last = bundle.last_trained
      ? `${fmtDate(bundle.last_trained)}${bundle.days_since_last !== null && bundle.days_since_last !== undefined ? ` (vor ${bundle.days_since_last} Tag${bundle.days_since_last === 1 ? "" : "en"})` : ""}`
      : "noch nie";
    const top = (period.top_exercises || []).length
      ? `<ul>${period.top_exercises.map((t) => `<li>${escapeHtml(t.name)} — ${fmtKg(t.weighted_volume)} (${t.sets} Sätze)</li>`).join("")}</ul>`
      : `<p class="hint">Keine Übungen im gewählten Zeitraum.</p>`;
    const roles = (bundle.roles || []).length
      ? `<p class="roles">Beteiligung: ${bundle.roles.map((r) => ROLE_LABELS[r] || r).join(" · ")}</p>`
      : "";
    const trend = strength && strength.trend_pct !== null && strength.trend_pct !== undefined
      ? `<p>Kraftentwicklung (28 d): <strong>${strength.trend_pct >= 0 ? "+" : ""}${strength.trend_pct.toFixed(1)} %</strong></p>`
      : `<p class="hint">Kraftentwicklung: Datenlage dünn.</p>`;
    return `<h3>${escapeHtml(bundle.name)}</h3>
      <p>${period.training_days || 0} Trainingstage · ${period.sets || 0} Sätze · ${fmtKg(period.weighted_volume || 0)} gewichtetes Volumen</p>
      <p>Zuletzt trainiert: ${escapeHtml(last)}</p>${roles}${trend}
      <p class="sub">Häufigste Übungen (Zeitraum):</p>${top}`;
  }

  _render() {
    if (!this._hass) return;
    const users = this._users();
    const body = this._currentUser();
    const mapped = new Set(Object.keys(GROUP_TO_REGIONS));
    const unmapped = body ? Object.values(body.activity).filter((g) => !mapped.has(g.muscle_group_id)) : [];
    const periodChips = Object.entries(PERIOD_DAYS).map(([key, days]) =>
      `<button class="chip${this._period === key ? " active" : ""}" data-period="${key}">${days === 84 ? "Letzte 12 Wochen" : `Letzte ${days} Tage`}</button>`).join("");
    const modeChips = MODES.map((m) =>
      `<button class="chip${this._mode === m.key ? " active" : ""}" data-mode="${m.key}">${m.label}</button>`).join("");
    const userChips = this.embedded
      ? ""
      : users.map((u) =>
      `<button class="chip user-chip${body && u.userId === body.userId ? " active" : ""}" data-user="${u.userId}">${escapeHtml(u.name)}</button>`).join("");
    const groupOptions = body ? Object.values(body.activity).map((g) =>
      `<option value="${escapeHtml(g.muscle_group_id)}"${this._selected === g.muscle_group_id ? " selected" : ""}>${escapeHtml(g.name)}</option>`).join("") : "";
    const legend = this._legend().map(([color, label]) =>
      `<span class="legend-item"><span class="swatch" style="background:${color}"></span>${escapeHtml(label)}</span>`).join("");
    const unmappedHtml = unmapped.length
      ? `<h3>Nicht anatomisch abbildbar</h3><ul>${unmapped.map((g) => `<li>${escapeHtml(g.name)} — ${((g.periods || {})[this._period]?.training_days || 0)} Trainingstage</li>`).join("")}</ul>`
      : "";

    this.shadowRoot.innerHTML = `
    <style>
      :host { display: block; }
      ha-card { padding: 16px; }
      h2 { margin: 0 0 12px; font-size: 20px; }
      .row { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; align-items: center; }
      .label { font-size: 12px; color: var(--secondary-text-color); margin-right: 4px; }
      .chip { border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); border-radius: 16px; padding: 4px 12px; cursor: pointer; font-size: 13px; }
      .chip.active { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
      .bodies { display: flex; gap: 12px; justify-content: center; flex-wrap: wrap; }
      .body-wrap { flex: 1 1 200px; max-width: 260px; }
      .body-svg { width: 100%; height: auto; display: block; }
      .silhouette, .head { fill: var(--body-base, #8a8f94); }
      .region { stroke: var(--divider-color, #666); stroke-width: 1; cursor: pointer; transition: fill .15s; }
      .region:hover, .region:focus { stroke: var(--primary-color); stroke-width: 2; outline: none; }
      .region.selected { stroke: var(--primary-color); stroke-width: 2.5; }
      @media (prefers-color-scheme: dark) { :host { --body-base: #565b60; } }
      .legend { display: flex; flex-wrap: wrap; gap: 10px; margin: 10px 0; font-size: 12px; }
      .legend-item { display: inline-flex; align-items: center; gap: 5px; }
      .swatch { width: 14px; height: 14px; border-radius: 4px; border: 1px solid var(--divider-color); display: inline-block; }
      .detail { margin-top: 12px; }
      .detail h3 { margin: 8px 0 4px; }
      .hint { color: var(--secondary-text-color); font-size: 13px; }
      .sub { color: var(--secondary-text-color); font-size: 12px; margin-bottom: 2px; }
      .roles { font-size: 13px; }
      select { max-width: 100%; }
    </style>
    <ha-card>
      <h2>Muskelaktivität</h2>
      ${this.embedded ? "" : `<div class="row"><span class="label">Benutzer</span>${userChips}</div>`}
      <div class="row"><span class="label">Zeitraum</span>${periodChips}</div>
      <div class="row"><span class="label">Darstellung</span>${modeChips}</div>
      <div class="bodies">
        <div class="body-wrap">${this._svg("front")}</div>
        <div class="body-wrap">${this._svg("back")}</div>
      </div>
      <div class="legend">${legend}</div>
      <div class="row"><span class="label">Muskelgruppe</span>
        <select id="group-select" aria-label="Muskelgruppe wählen"><option value="">— auswählen —</option>${groupOptions}</select>
      </div>
      <div class="detail">${this._detailHtml(body)}</div>
      ${unmappedHtml}
    </ha-card>`;

    this.shadowRoot.querySelectorAll("[data-period]").forEach((el) =>
      el.addEventListener("click", () => { this._period = el.dataset.period; this._render(); }));
    this.shadowRoot.querySelectorAll("[data-mode]").forEach((el) =>
      el.addEventListener("click", () => { this._mode = el.dataset.mode; this._render(); }));
    this.shadowRoot.querySelectorAll("[data-user]").forEach((el) =>
      el.addEventListener("click", () => this._selectUser(el.dataset.user)));
    this.shadowRoot.querySelectorAll(".region").forEach((el) => {
      el.addEventListener("click", () => { this._selected = el.dataset.group; this._render(); });
      el.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); this._selected = el.dataset.group; this._render(); }
      });
    });
    const select = this.shadowRoot.querySelector("#group-select");
    if (select) select.addEventListener("change", () => { this._selected = select.value || null; this._render(); });
  }
}

function fmtKg(value) {
  return `${Number(value || 0).toLocaleString("de-DE", { maximumFractionDigits: 0 })} kg`;
}
function fmtDate(iso) {
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("de-DE");
}
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

const PERIOD_DAYS = { last_7_days: 7, last_14_days: 14, last_28_days: 28, last_12_weeks: 84 };
const MODES = [
  { key: "frequency", label: "Trainingshäufigkeit" },
  { key: "volume", label: "Trainingsvolumen" },
  { key: "sets", label: "Trainingssätze" },
  { key: "recency", label: "Zuletzt trainiert" },
  { key: "strength", label: "Kraftentwicklung" },
];
const ROLE_LABELS = { primary: "Primär", secondary: "Sekundär", stabilizer: "Stabilisierend" };

const SILHOUETTE =
  "M88,50 C74,54 58,60 48,72 C40,82 38,100 40,118 C42,138 46,158 48,176 C49,192 50,202 52,208 L62,208 C60,192 59,178 59,162 C59,148 60,138 62,130 C64,146 64,170 66,196 C67,216 66,232 64,246 C62,262 60,280 62,296 C64,312 68,326 72,340 C74,358 74,378 72,398 L86,398 C88,378 89,360 88,344 C87,330 86,320 86,306 L92,306 C92,286 92,268 94,254 C95,248 98,244 100,244 C102,244 105,248 106,254 C108,268 108,286 108,306 L114,306 C114,320 113,330 112,344 C111,360 112,378 114,398 L128,398 C126,378 126,358 128,340 C132,326 136,312 138,296 C140,280 138,262 136,246 C134,232 133,216 134,196 C136,170 136,146 138,130 C140,138 141,148 141,162 C141,178 140,192 138,208 L148,208 C150,202 151,192 152,176 C154,158 158,138 160,118 C162,100 160,82 152,72 C142,60 126,54 112,50 Z";

const FRONT_DEFS = `
  <path id="m-traps-front" d="M90,52 C78,54 66,60 57,68 L63,75 C73,67 85,62 95,60 C96,56 95,53 90,52 Z"/>
  <path id="m-chest" d="M88,80 C76,82 64,90 60,102 C57,114 62,126 72,132 C82,137 92,136 96,130 C98,116 97,94 88,80 Z"/>
  <path id="m-deltoid" d="M57,68 C47,76 42,90 44,104 C46,116 55,122 63,118 C67,106 67,86 57,68 Z"/>
  <path id="m-biceps" d="M51,120 C49,138 51,156 56,168 C61,170 65,164 65,150 C65,136 61,124 51,120 Z"/>
  <path id="m-forearms" d="M55,172 C54,188 55,200 58,208 L66,206 C66,194 66,182 65,170 C61,168 57,169 55,172 Z"/>
  <path id="m-abs" d="M76,138 C74,162 76,190 88,202 L112,202 C124,190 126,162 124,138 C112,144 88,144 76,138 Z"/>
  <path id="m-obliques" d="M72,140 C66,154 66,174 72,190 C76,198 82,202 88,202 L88,152 C82,144 76,140 72,140 Z"/>
  <path id="m-core" d="M80,206 C82,218 88,226 100,228 C112,226 118,218 120,206 C108,212 92,212 80,206 Z"/>
  <path id="m-abductors" d="M70,230 C62,240 58,258 60,276 C64,284 70,282 72,270 C72,254 72,240 70,230 Z"/>
  <path id="m-quadriceps" d="M72,230 C66,254 64,284 68,310 C70,324 78,332 86,330 C92,314 94,288 94,264 C94,250 88,236 72,230 Z"/>
  <path id="m-adductors" d="M94,264 C92,284 92,306 94,324 C98,326 100,320 100,302 C100,284 99,270 94,264 Z"/>
  <path id="m-calves-front" d="M74,334 C72,354 73,376 77,392 L87,392 C88,374 89,354 88,336 C84,332 78,332 74,334 Z"/>
  <clipPath id="bodyClip-front"><path d="${SILHOUETTE}"/></clipPath>`;

const BACK_DEFS = `
  <path id="m-traps-back" d="M100,54 C92,58 84,64 76,72 C68,80 62,88 58,96 C70,94 86,90 96,82 C99,74 100,64 100,54 Z"/>
  <path id="m-rhomboids" d="M88,88 C80,94 76,104 78,116 C84,122 92,120 94,110 C95,102 93,92 88,88 Z"/>
  <path id="m-back-mid" d="M82,122 C76,136 76,154 82,168 C88,174 94,170 94,156 C94,142 90,130 82,122 Z"/>
  <path id="m-latissimus" d="M94,120 C84,132 76,150 74,170 C74,186 80,198 88,204 C92,190 94,170 94,150 C94,138 94,128 94,120 Z"/>
  <path id="m-erector" d="M94,64 C92,92 92,132 94,168 C94,188 96,204 98,216 L102,216 C104,204 106,188 106,168 C108,132 108,92 106,64 C102,66 98,66 94,64 Z"/>
  <path id="m-glutes" d="M74,228 C68,242 68,258 74,270 C82,278 92,276 96,266 C96,250 92,236 84,230 C80,228 77,228 74,228 Z"/>
  <path id="m-hamstrings" d="M72,276 C66,298 66,322 72,338 C78,344 86,342 88,330 C90,308 88,288 82,278 C79,275 75,275 72,276 Z"/>
  <path id="m-calves" d="M74,342 C70,362 70,382 76,396 L88,396 C90,380 90,360 88,344 C84,340 78,339 74,342 Z"/>
  <clipPath id="bodyClip-back"><path d="${SILHOUETTE}"/></clipPath>`;

function _pair(base, def, group) {
  return [
    { id: `${base}_left`, def, group },
    { id: `${base}_right`, def, group, mirror: true },
  ];
}

const FRONT_REGIONS = [
  ..._pair("traps_front", "m-traps-front", "traps"),
  ..._pair("chest", "m-chest", "chest"),
  ..._pair("deltoid_front", "m-deltoid", "shoulders"),
  ..._pair("biceps", "m-biceps", "biceps"),
  ..._pair("forearms", "m-forearms", "forearms"),
  { id: "abs", def: "m-abs", group: "abs" },
  ..._pair("obliques", "m-obliques", "obliques"),
  { id: "core", def: "m-core", group: "core" },
  ..._pair("abductors", "m-abductors", "abductors"),
  ..._pair("quadriceps", "m-quadriceps", "quadriceps"),
  ..._pair("adductors", "m-adductors", "adductors"),
  ..._pair("calves_front", "m-calves-front", "calves"),
];

const BACK_REGIONS = [
  { id: "traps_back", def: "m-traps-back", group: "traps" },
  ..._pair("deltoid_post", "m-deltoid", "shoulders"),
  ..._pair("triceps", "m-biceps", "triceps"),
  ..._pair("forearms_back", "m-forearms", "forearms"),
  ..._pair("rhomboids", "m-rhomboids", "rhomboids"),
  ..._pair("back_mid", "m-back-mid", "back"),
  ..._pair("latissimus", "m-latissimus", "lats"),
  { id: "erector_spinae", def: "m-erector", group: "erector_spinae" },
  ..._pair("glutes", "m-glutes", "glutes"),
  ..._pair("hamstrings", "m-hamstrings", "hamstrings"),
  ..._pair("calves", "m-calves", "calves"),
];

const REGION_TO_GROUP = {};
for (const region of [...FRONT_REGIONS, ...BACK_REGIONS]) REGION_TO_GROUP[region.id] = region.group;
const GROUP_TO_REGIONS = {};
for (const [regionId, groupId] of Object.entries(REGION_TO_GROUP)) {
  (GROUP_TO_REGIONS[groupId] ||= []).push(regionId);
}

customElements.define("hagym-muscle-map-card", HAGymMuscleMapCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "hagym-muscle-map-card",
  name: "HAGym Muscle Body Map",
  description: "Anatomische Muskelaktivitäts-Karte (Vorder-/Rückansicht)",
});
