(() => {
  // hagym-muscle-progress-card — Phase 3c/H5-Visualisierung (22.12.2026).
  // Zeigt den Muskelgruppen-Fortschritt aus den
  // HAFitnessUserMuscleProgressSensor-Entities: relative Stärke-Ratio
  // (e1RM ÷ Körpergewicht, über PRIMARY-Mappings), Theil-Sen-Trend
  // (trend_pct + trend_confidence) und ehrliche „kein Trend"-Gründe
  // (insufficient_days / insufficient_span) statt geratener Werte.
  const HAGYM_CARD_VERSION = "1.0.0";
  const HAGYM_CARD_UTILS_URL = `/hagym_static/hagym-card-utils.js?v=${HAGYM_CARD_VERSION}`;
  const HAGYM_CARD_UTILS_FALLBACK_URL = `/hagym_static/hagym-card-utils.js`;
  const FOCUS_STORAGE_KEY = "hagym.muscle-progress.focusUser";

  const getUtils = () => window.HAGymCardUtils;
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

  const num = (value) => {
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  };

  const fmt = (value, digits = 1) => {
    const n = num(value);
    if (n == null) return "–";
    return n.toFixed(digits).replace(".", ",");
  };

  const fmtRatio = (value) => {
    const n = num(value);
    if (n == null) return "–";
    return n.toFixed(3).replace(".", ",");
  };

  const esc = (value) => {
    const text = String(value ?? "");
    const utils = getUtils();
    if (utils?.escapeHtml) return utils.escapeHtml(text);
    return text
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  };

  const TREND_REASON_LABELS = {
    insufficient_days: "kein Trend — noch zu wenige Trainingstage (min. 6)",
    insufficient_span: "kein Trend — Spanne noch < 28 Tage",
    no_data: "kein Trend — keine Daten",
  };

  // ---------------------------------------------------------------------
  // Datensammlung: alle Entities mit is_muscle_progress-Flag.
  // Das Bundle liegt im Attr "muscle_groups" (muscle_group_id -> Bundle).
  // ---------------------------------------------------------------------
  const collectProgressData = (hass) => {
    const users = new Map();
    const ensureUser = (userId, userName) => {
      const key = String(userId);
      if (!users.has(key)) {
        users.set(key, {
          userId: key,
          userName: userName || key,
          named: !!userName,
          groups: {},
          bodyweightKg: null,
          windowDays: null,
          minTrendDays: null,
          minTrendSpanDays: null,
        });
      } else if (userName && !users.get(key).named) {
        users.get(key).userName = userName;
        users.get(key).named = true;
      }
      return users.get(key);
    };
    Object.entries(hass?.states || {}).forEach(([entityId, stateObj]) => {
      const attrs = stateObj?.attributes || {};
      if (attrs.is_muscle_progress !== true) return;
      const userId = attrs.user_id;
      if (userId == null || userId === "") return;
      const user = ensureUser(userId, attrs.user_name);
      user.bodyweightKg = num(attrs.bodyweight_kg);
      user.windowDays = num(attrs.window_days);
      user.minTrendDays = num(attrs.min_trend_days);
      user.minTrendSpanDays = num(attrs.min_trend_span_days);
      if (attrs.muscle_groups && typeof attrs.muscle_groups === "object") {
        user.groups = attrs.muscle_groups;
      }
    });
    return users;
  };

  const sortedUsers = (users) =>
    Array.from(users.values()).sort((a, b) => {
      if (a.named !== b.named) return a.named ? -1 : 1;
      return a.userName.localeCompare(b.userName);
    });

  const sortedGroups = (groups) =>
    Object.values(groups || {})
      .filter((g) => g && typeof g === "object")
      .sort((a, b) => {
        const ra = num(a.ratio);
        const rb = num(b.ratio);
        if (ra != null && rb == null) return -1;
        if (ra == null && rb != null) return 1;
        if (ra != null && rb != null && ra !== rb) return rb - ra;
        return String(a.name || a.muscle_group_id || "").localeCompare(
          String(b.name || b.muscle_group_id || ""),
        );
      });

  const confidenceChip = (conf) => {
    const c = num(conf);
    if (c == null) return "";
    const label = c >= 0.7 ? "hohe Sicherheit" : c >= 0.4 ? "mittlere Sicherheit" : "niedrige Sicherheit";
    const color = c >= 0.7 ? "#66bb6a" : c >= 0.4 ? "#ffb300" : "#ef5350";
    return `<span class="conf" style="background:${color};">${label}</span>`;
  };

  class HagymMuscleProgressCard extends HTMLElement {
    constructor() {
      super();
      this._hass = null;
      this._config = {};
      this.attachShadow({ mode: "open" });
      loadHAGymCardUtils()
        .then(() => this._render())
        .catch(() => this._render());
    }

    setConfig(config) {
      this._config = config || {};
    }

    set hass(hass) {
      this._hass = hass;
      this._render();
    }

    get hass() {
      return this._hass;
    }

    static getStubConfig() {
      return { type: "custom:hagym-muscle-progress-card" };
    }

    _focusUserId() {
      try {
        return window.localStorage.getItem(FOCUS_STORAGE_KEY) || "";
      } catch {
        return "";
      }
    }

    _setFocusUserId(userId) {
      try {
        window.localStorage.setItem(FOCUS_STORAGE_KEY, userId);
      } catch {
        // Persistenz optional.
      }
    }

    _render() {
      const root = this.shadowRoot;
      if (!root) return;
      const users = collectProgressData(this._hass);
      let list = sortedUsers(users);
      const ownId = this._hass?.user?.id ? String(this._hass.user.id) : null;
      if (ownId && list.some((u) => u.userId === ownId)) list = list.filter((u) => u.userId === ownId);
      if (!list.length) {
        root.innerHTML = `
          <ha-card>
            <div class="pad">Muskelgruppen-Fortschritt: keine Daten (kein Sensor gefunden).</div>
          </ha-card>
          <style>.pad { padding: 16px; }</style>`;
        return;
      }
      const preferred = this._focusUserId();
      const selected =
        list.find((u) => u.userId === preferred) || list.find((u) => u.named) || list[0];
      const chips = list.length > 1
        ? list
        .map(
          (u) =>
            `<button class="chip${u.userId === selected.userId ? " active" : ""}" data-user="${esc(u.userId)}">${esc(u.userName)}</button>`,
        )
        .join("") : "";
      const groups = sortedGroups(selected.groups);
      const rows = groups
        .map((g) => {
          const trend = num(g.trend_pct);
          const trendHtml =
            trend != null
              ? `<span class="trend ${trend > 0 ? "up" : trend < 0 ? "down" : "flat"}">${trend > 0 ? "▲" : trend < 0 ? "▼" : "●"} ${fmt(trend)} %</span> ${confidenceChip(g.trend_confidence)}`
              : `<span class="muted">${esc(TREND_REASON_LABELS[g.trend_reason] || "kein Trend")}</span>`;
          const fallbackNote =
            g.ratio_basis === "secondary_fallback"
              ? ` <span class="muted">(Fallback: sekundäre Übung)</span>`
              : "";
          return `
            <div class="row">
              <span class="gname">${esc(g.name || g.muscle_group_id || "–")}</span>
              <span class="nums">
                <b>${fmtRatio(g.ratio)}×</b> KG
                <span class="muted">· e1RM ${fmt(g.e1rm_current, 0)} kg</span>
                ${fallbackNote}
              </span>
              <span class="trend-cell">${trendHtml}</span>
            </div>`;
        })
        .join("");
      root.innerHTML = `
        <ha-card>
          <div class="pad">
            <div class="header">
              <h2>Muskelgruppen-Fortschritt</h2>
              <span class="chips">${chips}</span>
            </div>
            ${
              groups.length
                ? rows
                : `<div class="muted" style="margin-top:12px;">Noch keine Muskelgruppen-Daten für ${esc(selected.userName)}.</div>`
            }
            <div class="footer">
              ${esc(selected.userName)} · Ratio = e1RM ÷ Körpergewicht${selected.bodyweightKg ? ` (${fmt(selected.bodyweightKg, 1)} kg)` : ""} · Trend = Theil-Sen über Tages-Best-e1RM
            </div>
          </div>
        </ha-card>
        <style>
          .pad { padding: 16px; }
          .header { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
          h2 { margin: 0; font-size: 1.1rem; }
          .chips { display: flex; gap: 6px; flex-wrap: wrap; }
          .chip { border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff); color: var(--primary-text-color, #222); border-radius: 999px; padding: 4px 12px; cursor: pointer; }
          .chip.active { background: var(--primary-color, #03a9f4); color: white; border-color: var(--primary-color, #03a9f4); }
          .row { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: baseline; padding: 8px 0; border-bottom: 1px solid var(--divider-color, #eee); }
          .gname { min-width: 130px; font-weight: 600; }
          .nums { font-variant-numeric: tabular-nums; }
          .trend-cell { margin-left: auto; }
          .trend.up { color: #43a047; font-weight: 700; }
          .trend.down { color: #e53935; font-weight: 700; }
          .trend.flat { color: var(--secondary-text-color, #666); font-weight: 600; }
          .conf { padding: 2px 8px; border-radius: 999px; color: #111; font-size: 0.8rem; font-weight: 600; }
          .muted { color: var(--secondary-text-color, #666); font-size: 0.9rem; }
          .footer { margin-top: 12px; font-size: 0.8rem; color: var(--secondary-text-color, #666); }
        </style>`;
      root.querySelectorAll(".chip").forEach((chip) => {
        chip.addEventListener("click", () => {
          this._setFocusUserId(chip.dataset.user || "");
          this._render();
        });
      });
    }
  }

  customElements.define("hagym-muscle-progress-card", HagymMuscleProgressCard);
})();
