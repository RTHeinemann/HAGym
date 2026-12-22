(() => {
  const HAGYM_CARD_VERSION = "1.0.0.2";
  const HAGYM_CARD_UTILS_URL = `/hagym_static/hagym-card-utils.js?v=${HAGYM_CARD_VERSION}`;
  const HAGYM_CARD_UTILS_FALLBACK_URL = "/hagym_static/hagym-card-utils.js";
  const getUtils = () => window.HAGymCardUtils;
  const utils = new Proxy({}, { get: (_target, prop) => getUtils()?.[prop] });
  const missingUtilsMessage =
    "HAGymCardUtils missing. Could not load /hagym_static/hagym-card-utils.js.";
  const loadHAGymCardUtils = () => {
    if (getUtils()) return Promise.resolve(getUtils());
    if (window.HAGymCardUtilsLoadingPromise) return window.HAGymCardUtilsLoadingPromise;
    const waitForUtils = (resolve, reject) => {
      const startedAt = Date.now();
      const interval = window.setInterval(() => {
        if (getUtils()) {
          window.clearInterval(interval);
          resolve(getUtils());
        } else if (Date.now() - startedAt > 5000) {
          window.clearInterval(interval);
          reject(new Error("Timed out waiting for HAGymCardUtils"));
        }
      }, 50);
    };
    window.HAGymCardUtilsLoadingPromise = new Promise((resolve, reject) => {
      const existing = document.querySelector('script[data-hagym-card-utils="true"]');
      if (existing) {
        waitForUtils(resolve, reject);
        return;
      }
      const tryLoad = (src) => {
        const script = document.createElement("script");
        script.type = "module";
        script.src = src;
        script.dataset.hagymCardUtils = "true";
        script.onload = () => {
          if (getUtils()) resolve(getUtils());
          else reject(new Error("hagym-card-utils.js loaded but HAGymCardUtils missing"));
        };
        script.onerror = () => {
          script.remove();
          if (src !== HAGYM_CARD_UTILS_FALLBACK_URL) {
            tryLoad(HAGYM_CARD_UTILS_FALLBACK_URL);
            return;
          }
          reject(new Error("Failed to load hagym-card-utils.js"));
        };
        document.head.appendChild(script);
      };
      tryLoad(HAGYM_CARD_UTILS_URL);
    })
      .catch((error) => {
        window.HAGymCardUtilsLoadingPromise = null;
        throw error;
      })
      .then((loadedUtils) => {
        window.HAGymCardUtilsLoadingPromise = Promise.resolve(loadedUtils);
        return loadedUtils;
      });
    return window.HAGymCardUtilsLoadingPromise;
  };

  // Epley: geschätzter 1RM aus Gewicht x Wdh. reps<=1 => Messwert (kein Formel-Boost),
  // konsistent zur Backend-Logik in strength.py (estimate_1rm).
  const epley = (weight, reps) => {
    const w = Number(weight);
    const r = Number(reps);
    if (!Number.isFinite(w) || w <= 0 || !Number.isFinite(r) || r < 1) return null;
    if (r <= 1) return w;
    return w * (1 + r / 30);
  };

  const formatKg = (value) => {
    if (value == null || !Number.isFinite(value)) return "–";
    if (Number.isInteger(value)) return String(value);
    return value.toFixed(1);
  };

  // Samle pro User: Ziele (is_strength_goal) + aktueller e1RM (field=estimated_1rm).
  const collectUserData = (hass) => {
    const users = new Map();
    const ensureUser = (userId, userName) => {
      if (!users.has(userId)) {
        users.set(userId, {
          userId,
          userName: userName || userId,
          goals: {}, // exercise_id -> {weight, reps, name}
          current: {}, // exercise_id -> e1RM
        });
      } else if (userName && !users.get(userId).userName) {
        users.get(userId).userName = userName;
      }
      return users.get(userId);
    };
    Object.entries(hass.states || {}).forEach(([entityId, stateObj]) => {
      const attrs = stateObj?.attributes || {};
      const userId = attrs.user_id;
      const exerciseId = attrs.exercise_id;
      if (!userId || !exerciseId) return;
      const state = stateObj.state;
      if (attrs.is_strength_goal === true) {
        const weight = Number(state);
        const reps = Number(attrs.target_reps);
        if (Number.isFinite(weight)) {
          ensureUser(userId, attrs.user_name).goals[exerciseId] = {
            weight,
            reps: Number.isFinite(reps) ? reps : null,
            name: attrs.exercise_name || exerciseId,
            // Phase 2c: "noch X Trainings bis Ziel"-Projektion (Backend:
            // projection.py -> Sensor-Attr projection).
            projection: attrs.projection || null,
          };
        }
        return;
      }
      if (attrs.field === "estimated_1rm") {
        const current = Number(state);
        if (Number.isFinite(current)) {
          ensureUser(userId, attrs.user_name).current[exerciseId] = current;
        }
      }
    });
    return users;
  };

  const STYLE_HTML = `
    <style>
      :host {
        display: block;
      }
      ha-card {
        padding: 16px;
      }
      .hint {
        padding: 12px 14px;
        border-radius: 14px;
        background: color-mix(in srgb, var(--secondary-text-color) 10%, transparent);
        color: var(--secondary-text-color);
        font-size: 0.9rem;
      }
      .user-block + .user-block {
        margin-top: 18px;
        padding-top: 14px;
        border-top: 1px solid var(--divider-color);
      }
      .user-head {
        display: flex;
        align-items: center;
        gap: 8px;
        font-size: 1rem;
        font-weight: 700;
        margin-bottom: 10px;
      }
      .row {
        padding: 8px 0;
      }
      .row-head {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: 10px;
        flex-wrap: wrap;
      }
      .label {
        font-size: 0.92rem;
        font-weight: 600;
        min-width: 110px;
      }
      .values {
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
        justify-content: flex-end;
      }
      .current {
        font-size: 1rem;
        font-weight: 700;
      }
      .goal {
        font-size: 0.84rem;
        color: var(--secondary-text-color);
      }
      .chip {
        font-size: 0.75rem;
        font-weight: 600;
        padding: 2px 8px;
        border-radius: 999px;
      }
      .chip-ok {
        background: color-mix(in srgb, var(--success-color, #4caf50) 18%, transparent);
        color: var(--success-color, #4caf50);
      }
      .chip-proj {
        background: color-mix(in srgb, var(--info-color, #2196f3) 16%, transparent);
        color: var(--info-color, #2196f3);
      }
      .chip-neutral {
        background: color-mix(in srgb, var(--secondary-text-color) 14%, transparent);
        color: var(--secondary-text-color);
      }
      .track {
        margin-top: 6px;
        height: 10px;
        border-radius: 999px;
        background: color-mix(in srgb, var(--primary-color) 10%, var(--divider-color));
        overflow: hidden;
      }
      .fill {
        height: 100%;
        border-radius: 999px;
      }
      .fill-main { background: var(--primary-color); }
      .fill-ok { background: var(--success-color, #4caf50); }
      .btn {
        border: none;
        background: transparent;
        color: var(--primary-color);
        cursor: pointer;
        font-size: 0.85rem;
        padding: 2px 6px;
        border-radius: 8px;
      }
      .btn:hover {
        background: color-mix(in srgb, var(--primary-color) 12%, transparent);
      }
      .btn-save { color: var(--success-color, #4caf50); font-weight: 700; }
      .edit-row {
        display: flex;
        gap: 6px;
        margin-top: 6px;
        align-items: center;
        flex-wrap: wrap;
      }
      .edit-input {
        flex: 1;
        min-width: 90px;
        padding: 6px 10px;
        border-radius: 10px;
        border: 1px solid var(--divider-color);
        background: var(--card-background-color);
        color: var(--primary-text-color);
        font-size: 0.9rem;
      }
    </style>`;

  class HAGymStrengthGoalsCard extends HTMLElement {
    constructor() {
      super();
      this._config = {};
      this._hass = null;
      // "<userId>|<exerciseId>" while the inline goal editor is open
      this._editing = null;
      this._editWeight = "";
      this._editReps = "";
      this._renderKey = null;
      this._configRev = 0;
      this.attachShadow({ mode: "open" });
    }

    setConfig(config) {
      this._config = config || {};
      this._configRev = (this._configRev || 0) + 1;
      this._render();
    }

    set hass(hass) {
      this._hass = hass;
      // Mobile-Fix (gleiche Lektion wie Body-Goals-Card): Solange der
      // Inline-Editor offen ist, darf das DOM NICHT neu gebaut werden —
      // sonst stirbt der Fokus und die virtuelle Tastatur schließt sofort.
      if (this._editing) return;
      this._render();
    }

    get hass() {
      return this._hass;
    }

    getCardSize() {
      return 3;
    }

    static getStubConfig() {
      return { type: "custom:hagym-strength-goals-card" };
    }

    _allowedUsers(users) {
      const configured = this._config.users;
      if (Array.isArray(configured) && configured.length) {
        return new Set(configured.map((entry) => String(entry)));
      }
      // Standard: nur die eigene Lane des eingeloggten HA-Users.
      const ownId = this._hass?.user?.id ? String(this._hass.user.id) : null;
      if (ownId && users?.has(ownId)) return new Set([ownId]);
      return null;
    }

    _onEditToggle(userId, exerciseId, weight, reps) {
      const token = `${userId}|${exerciseId}`;
      if (this._editing === token) {
        this._editing = null;
        this._editWeight = "";
        this._editReps = "";
      } else {
        this._editing = token;
        this._editWeight = weight != null ? String(weight) : "";
        this._editReps = reps != null ? String(reps) : "";
      }
      this._render();
    }

    _setEditWeight(value) {
      this._editWeight = value;
    }

    _setEditReps(value) {
      this._editReps = value;
    }

    async _onEditSave(userId, exerciseId) {
      const weight = Number(this._editWeight);
      const reps = Number(this._editReps);
      if (!Number.isFinite(weight) || weight <= 0) return;
      if (!Number.isFinite(reps) || reps < 1) return;
      try {
        await this._hass.callService("ha_fitness", "save_strength_goal", {
          exercise: exerciseId,
          target_weight: weight,
          target_reps: Math.round(reps),
          user_id: userId,
          source: "strength_goals_card",
        });
      } catch (error) {
        // Surface the failure in the console instead of throwing into the dashboard.
        console.error("HAGym strength goals card: save_strength_goal failed", error);
      }
      this._editing = null;
      this._editWeight = "";
      this._editReps = "";
      this._render();
    }

    _rowHtml(userId, exerciseId, goal, current) {
      const editing = this._editing === `${userId}|${exerciseId}`;
      const goalE1rm = goal ? epley(goal.weight, goal.reps ?? 1) : null;
      const pct =
        goalE1rm != null && current != null && goalE1rm > 0
          ? Math.max(0, Math.min(1, current / goalE1rm))
          : null;
      const goalReached =
        goalE1rm != null && current != null && current >= goalE1rm;

      const goalText = goal
        ? `Ziel ${formatKg(goal.weight)} kg × ${goal.reps ?? "?"} Wdh.` +
          (goalE1rm != null ? ` (≈ ${formatKg(goalE1rm)} kg 1RM)` : "")
        : "kein Ziel";
      const currentText =
        current == null ? "keine Daten" : `e1RM ${formatKg(current)} kg`;

      let chipHtml = "";
      if (goalReached) {
        chipHtml = `<span class="chip chip-ok">Ziel erreicht</span>`;
      } else if (pct != null) {
        chipHtml = `<span class="chip chip-neutral">${Math.round(pct * 100)} %</span>`;
      }

      // Phase 2c: Projektions-Chip "noch ~X TE (~Y Wochen)".
      const proj = goal?.projection;
      let projChipHtml = "";
      if (proj && proj.status === "projected") {
        const sessions = proj.sessions_until_goal;
        const weeks = proj.weeks_until_goal;
        const long = proj.long_horizon ? " · langer Zeitraum" : "";
        const tip = proj.message_de || "";
        projChipHtml = `<span class="chip chip-proj" title="${tip}">noch ~${sessions} TE · ~${weeks} Wo${long}</span>`;
      }

      let barHtml = "";
      if (pct != null) {
        const pctText = Math.round(pct * 100);
        const fillClass = goalReached ? "fill-ok" : "fill-main";
        barHtml = `
          <div class="track" title="${pctText}% zum Ziel">
            <div class="fill ${fillClass}" style="width:${pctText}%"></div>
          </div>`;
      }

      const editHtml = editing
        ? `
          <div class="edit-row">
            <input type="number" class="edit-input" value="${this._editWeight}"
              step="0.5" inputmode="decimal" placeholder="kg"
              oninput="this.getRootNode().host._setEditWeight(this.value)">
            <input type="number" class="edit-input" value="${this._editReps}"
              step="1" inputmode="numeric" placeholder="Wdh."
              oninput="this.getRootNode().host._setEditReps(this.value)">
            <button class="btn btn-save"
              onclick="this.getRootNode().host._onEditSave('${userId}','${exerciseId}')">OK</button>
            <button class="btn"
              onclick="this.getRootNode().host._onEditToggle('${userId}','${exerciseId}')">Abbrechen</button>
          </div>`
        : "";

      const safeName = utils.escapeHtml
        ? utils.escapeHtml(goal?.name || exerciseId)
        : goal?.name || exerciseId;

      return `
        <div class="row">
          <div class="row-head">
            <span class="label">${safeName}</span>
            <span class="values">
              <span class="current">${currentText}</span>
              <span class="goal">${goalText}</span>
              ${chipHtml}
              ${projChipHtml}
              <button class="btn" title="Ziel bearbeiten"
                onclick="this.getRootNode().host._onEditToggle('${userId}','${exerciseId}',${goal ? goal.weight : "null"},${goal && goal.reps != null ? goal.reps : "null"})">✎</button>
            </span>
          </div>
          ${barHtml}
          ${editHtml}
        </div>`;
    }

    _render() {
      if (!this.shadowRoot) return;
      if (!this._hass) {
        this._renderKey = null;
        this.shadowRoot.innerHTML = `${STYLE_HTML}<ha-card><div class="hint">Warte auf Home Assistant…</div></ha-card>`;
        return;
      }
      // Rebuild nur wenn sich Daten oder Editor-Zustand geändert haben.
      const key = `${this._editing || ""}|${this._configRev}|${this._dataKey()}`;
      if (key === this._renderKey) return;
      this._renderKey = key;
      loadHAGymCardUtils()
        .then(() => this._renderBody())
        .catch(() => {
          this._renderKey = null;
          this.shadowRoot.innerHTML = `${STYLE_HTML}<ha-card><div class="hint">${missingUtilsMessage}</div></ha-card>`;
        });
    }

    _dataKey() {
      const states = this._hass?.states || {};
      const parts = [];
      for (const entityId of Object.keys(states).sort()) {
        const attrs = states[entityId]?.attributes || {};
        if (!attrs.user_id || !attrs.exercise_id) continue;
        if (attrs.is_strength_goal !== true && attrs.field !== "estimated_1rm") continue;
        const projPart =
          attrs.is_strength_goal === true
            ? `|${attrs.projection?.status || ""}:${attrs.projection?.sessions_until_goal ?? ""}`
            : "";
        parts.push(`${entityId}:${states[entityId].state}${projPart}`);
      }
      return parts.join(",");
    }

    _renderBody() {
      const users = collectUserData(this._hass);
      const allowedUsers = this._allowedUsers(users);

      const blocks = [];
      Array.from(users.values())
        .filter((user) => !allowedUsers || allowedUsers.has(user.userId))
        .forEach((user) => {
          const exerciseIds = Object.keys(user.goals).sort((a, b) => {
            const nameA = user.goals[a]?.name || a;
            const nameB = user.goals[b]?.name || b;
            return nameA.localeCompare(nameB, "de");
          });
          const rows = exerciseIds
            .map((exerciseId) =>
              this._rowHtml(
                user.userId,
                exerciseId,
                user.goals[exerciseId] ?? null,
                user.current[exerciseId] ?? null
              )
            )
            .join("");
          const safeUserName = utils.escapeHtml
            ? utils.escapeHtml(user.userName)
            : user.userName;
          blocks.push(`
            <div class="user-block">
              <div class="user-head">🏋️ ${safeUserName}</div>
              ${rows}
            </div>`);
        });

      const bodyHtml = blocks.length
        ? blocks.join("")
        : `<div class="hint">Keine Stärke-Ziele gefunden. Ziel setzen per Service ha_fitness.save_strength_goal (exercise, target_weight, target_reps, user_id).</div>`;

      this.shadowRoot.innerHTML = `${STYLE_HTML}<ha-card>${bodyHtml}</ha-card>`;
    }
  }

  if (!customElements.get("hagym-strength-goals-card")) {
    customElements.define("hagym-strength-goals-card", HAGymStrengthGoalsCard);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === "hagym-strength-goals-card")) {
    window.customCards.push({
      type: "hagym-strength-goals-card",
      name: "HAGym Strength Goals Card",
      description: "Per-user strength goals: current e1RM vs. target weight x reps.",
      preview: true,
    });
  }
})();
