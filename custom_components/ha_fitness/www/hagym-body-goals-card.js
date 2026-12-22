(() => {
  const HAGYM_CARD_VERSION = "1.0.0.1";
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

  // ------------------------------------------------------------------
  // Metric metadata: display label, unit, goal direction.
  // direction "lower"  -> smaller is better (body fat, visceral fat)
  // direction "higher" -> bigger is better (muscle mass)
  // direction "neutral"-> no inherent direction (bodyweight, height)
  // ------------------------------------------------------------------
  const METRICS = {
    bodyweight: { label: "Körpergewicht", unit: "kg", direction: "neutral" },
    height_cm: { label: "Körpergröße", unit: "cm", direction: "neutral" },
    body_fat_pct: { label: "Körperfett", unit: "%", direction: "lower" },
    muscle_mass_kg: { label: "Muskelmasse", unit: "kg", direction: "higher" },
    visceral_fat_level: { label: "Viszeralfett", unit: "", direction: "lower" },
  };
  const METRIC_ORDER = [
    "bodyweight",
    "height_cm",
    "body_fat_pct",
    "muscle_mass_kg",
    "visceral_fat_level",
  ];

  const clamp01 = (value) => Math.max(0, Math.min(1, value));

  const formatValue = (value, metricKey) => {
    if (value == null || Number.isNaN(value)) return "–";
    if (metricKey === "visceral_fat_level") return String(Math.round(value));
    if (Number.isInteger(value)) return String(value);
    return value.toFixed(1);
  };

  // Progress toward the goal for directional metrics; null for neutral ones.
  const progressPct = (direction, current, goal) => {
    if (goal == null || current == null || !(goal > 0)) return null;
    if (direction === "lower") {
      return current <= goal ? 1 : clamp01(goal / current);
    }
    if (direction === "higher") {
      return current >= goal ? 1 : clamp01(current / goal);
    }
    return null;
  };

  // Collect per-user current values and goals from HA states by discovery attrs.
  const collectUserData = (hass) => {
    const users = new Map();
    const ensureUser = (userId, userName) => {
      if (!users.has(userId)) {
        users.set(userId, { userId, userName: userName || userId, current: {}, goals: {} });
      } else if (userName && !users.get(userId).userName) {
        users.get(userId).userName = userName;
      }
      return users.get(userId);
    };
    Object.entries(hass.states || {}).forEach(([entityId, stateObj]) => {
      const attrs = stateObj?.attributes || {};
      const userId = attrs.user_id;
      const metricKey = attrs.metric;
      if (!userId || !metricKey || !(metricKey in METRICS)) return;
      const state = stateObj.state;
      if (state === "unavailable" || state === "unknown") return;
      const userName = attrs.user_name;
      if (attrs.is_goal === true) {
        const goal = Number(state);
        if (Number.isFinite(goal)) ensureUser(userId, userName).goals[metricKey] = goal;
        return;
      }
      const current = Number(state);
      if (Number.isFinite(current)) ensureUser(userId, userName).current[metricKey] = current;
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
      }
      .edit-input {
        flex: 1;
        min-width: 0;
        padding: 6px 10px;
        border-radius: 10px;
        border: 1px solid var(--divider-color);
        background: var(--card-background-color);
        color: var(--primary-text-color);
        font-size: 0.9rem;
      }
    </style>`;

  class HAGymBodyGoalsCard extends HTMLElement {
    constructor() {
      super();
      this._config = {};
      this._hass = null;
      this._editing = null; // "<userId>|<metricKey>" while the inline goal editor is open
      this._editValue = "";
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
      // Mobile fix: HA ruft den Setter bei jedem State-Push auf. Solange der
      // Inline-Editor offen ist, darf das DOM NICHT neu gebaut werden — sonst
      // stirbt das fokussierte Eingabefeld und die virtuelle Tastatur
      // schließt sich sofort wieder.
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
      return { type: "custom:hagym-body-goals-card" };
    }

    _allowedMetrics() {
      const configured = this._config.metrics;
      if (Array.isArray(configured) && configured.length) {
        return METRIC_ORDER.filter((key) => configured.includes(key));
      }
      return METRIC_ORDER;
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

    _onEditToggle(userId, metricKey) {
      const token = `${userId}|${metricKey}`;
      this._editing = this._editing === token ? null : token;
      this._editValue = "";
      this._render();
    }

    async _onEditSave(userId, metricKey) {
      const value = Number(this._editValue);
      if (!Number.isFinite(value)) return;
      const serviceData = { user_id: userId, source: "goals_card" };
      serviceData[metricKey] = value;
      try {
        await this._hass.callService("ha_fitness", "save_body_goal", serviceData);
      } catch (error) {
        // Surface the failure in the console instead of throwing into the dashboard.
        console.error("HAGym body goals card: save_body_goal failed", error);
      }
      this._editing = null;
      this._editValue = "";
      this._render();
    }

    _rowHtml(userId, metricKey, current, goal) {
      const meta = METRICS[metricKey];
      const pct = progressPct(meta.direction, current, goal);
      const goalReached =
        goal != null &&
        current != null &&
        ((meta.direction === "lower" && current <= goal) ||
          (meta.direction === "higher" && current >= goal));
      const editing = this._editing === `${userId}|${metricKey}`;

      const currentText =
        current == null ? "keine Messung" : `${formatValue(current, metricKey)} ${meta.unit}`.trim();
      const goalText =
        goal == null
          ? "kein Ziel gesetzt"
          : `Ziel ${formatValue(goal, metricKey)} ${meta.unit}`.trim();

      let chipHtml = "";
      if (goalReached) {
        chipHtml = `<span class="chip chip-ok">Ziel erreicht</span>`;
      } else if (current != null && goal != null && meta.direction === "neutral") {
        const delta = current - goal;
        const sign = delta > 0 ? "+" : "";
        chipHtml = `<span class="chip chip-neutral">${sign}${formatValue(delta, metricKey)} ${meta.unit}</span>`;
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
            <input type="number" class="edit-input" value="${this._editValue}"
              step="0.1" inputmode="decimal"
              oninput="this.getRootNode().host._setEditValue(this.value)">
            <button class="btn btn-save"
              onclick="this.getRootNode().host._onEditSave('${userId}','${metricKey}')">OK</button>
            <button class="btn"
              onclick="this.getRootNode().host._onEditToggle('${userId}','${metricKey}')">Abbrechen</button>
          </div>`
        : "";

      return `
        <div class="row">
          <div class="row-head">
            <span class="label">${meta.label}</span>
            <span class="values">
              <span class="current">${currentText}</span>
              <span class="goal">${goalText}</span>
              ${chipHtml}
              <button class="btn" title="Ziel bearbeiten"
                onclick="this.getRootNode().host._onEditToggle('${userId}','${metricKey}')">✎</button>
            </span>
          </div>
          ${barHtml}
          ${editHtml}
        </div>`;
    }

    _setEditValue(value) {
      this._editValue = value;
    }

    _render() {
      if (!this.shadowRoot) return;
      if (!this._hass) {
        this._renderKey = null;
        this.shadowRoot.innerHTML = `${STYLE_HTML}<ha-card><div class="hint">Warte auf Home Assistant…</div></ha-card>`;
        return;
      }
      // Rebuild nur wenn sich Daten oder Editor-Zustand geändert haben —
      // sonst flickert die Card und auf Mobile stirbt der Fokus beim Tippen.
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
        const metricKey = attrs.metric;
        if (!attrs.user_id || !metricKey || !(metricKey in METRICS)) continue;
        parts.push(`${entityId}:${states[entityId].state}`);
      }
      return parts.join(",");
    }

    _renderBody() {
      const users = collectUserData(this._hass);
      const allowedUsers = this._allowedUsers(users);
      const allowedMetrics = this._allowedMetrics();

      const blocks = [];
      Array.from(users.values())
        .filter((user) => !allowedUsers || allowedUsers.has(user.userId))
        .forEach((user) => {
          const rows = allowedMetrics
            .map((metricKey) =>
              this._rowHtml(
                user.userId,
                metricKey,
                user.current[metricKey] ?? null,
                user.goals[metricKey] ?? null
              )
            )
            .join("");
          const safeUserName = utils.escapeHtml
            ? utils.escapeHtml(user.userName)
            : user.userName;
          blocks.push(`
            <div class="user-block">
              <div class="user-head">👤 ${safeUserName}</div>
              ${rows}
            </div>`);
        });

      const bodyHtml = blocks.length
        ? blocks.join("")
        : `<div class="hint">Keine Körperwerte gefunden. Es wurden keine HAGym-Entitäten mit user_id/metric Attributen erkannt.</div>`;

      this.shadowRoot.innerHTML = `${STYLE_HTML}<ha-card>${bodyHtml}</ha-card>`;
    }
  }

  if (!customElements.get("hagym-body-goals-card")) {
    customElements.define("hagym-body-goals-card", HAGymBodyGoalsCard);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === "hagym-body-goals-card")) {
    window.customCards.push({
      type: "hagym-body-goals-card",
      name: "HAGym Body Goals Card",
      description: "Per-user body metrics: current values vs. goal targets with progress.",
      preview: true,
    });
  }
})();