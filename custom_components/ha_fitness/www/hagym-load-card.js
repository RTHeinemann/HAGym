(() => {
  // hagym-load-card — H3-Visualisierung (22.12.2026).
  // Zeigt die Belastungssteuerung aus den HAFitnessLoadSensor-Entities:
  // ACWR (7-Tage- vs. 28-Tage-Tagesdurchschnitt), Zone, Volumenlast,
  // primäre Sätze/Woche pro Muskelgruppe gegen die Schoenfeld-Landmarks
  // (10-20) und das Deload-Flag. Ehrlich-Regel: ohne Datenlage
  // (status != ok) zeigt die Card „noch nicht genug Daten" statt einer
  // geratenen Zahl — exakt wie der Sensor.
  const HAGYM_CARD_VERSION = "1.0.0";
  const HAGYM_CARD_UTILS_URL = `/hagym_static/hagym-card-utils.js?v=${HAGYM_CARD_VERSION}`;
  const HAGYM_CARD_UTILS_FALLBACK_URL = `/hagym_static/hagym-card-utils.js`;
  const FOCUS_STORAGE_KEY = "hagym.load.focusUser";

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

  const ZONES = {
    low: { label: "Unterlastet", color: "#64b5f6" },
    sweet_spot: { label: "Sweet Spot", color: "#66bb6a" },
    elevated: { label: "Erhöht", color: "#ffb300" },
    spike: { label: "Spike!", color: "#ef5350" },
  };

  const LANDMARK_LABELS = {
    below: { label: "unter 10", color: "#ffb300" },
    in_range: { label: "10–20", color: "#66bb6a" },
    above: { label: "über 20", color: "#ef5350" },
  };

  // ---------------------------------------------------------------------
  // Datensammlung: alle Entities mit is_load_status-Flag, je User-Lane.
  // ---------------------------------------------------------------------
  const collectLoadData = (hass) => {
    const users = new Map();
    const ensureUser = (userId, userName) => {
      const key = String(userId);
      if (!users.has(key)) {
        users.set(key, {
          userId: key,
          userName: userName || key,
          named: !!userName,
          load: null,
        });
      } else if (userName && !users.get(key).named) {
        users.get(key).userName = userName;
        users.get(key).named = true;
      }
      return users.get(key);
    };
    Object.entries(hass?.states || {}).forEach(([entityId, stateObj]) => {
      const attrs = stateObj?.attributes || {};
      if (attrs.is_load_status !== true) return;
      const userId = attrs.user_id;
      if (userId == null || userId === "") return;
      const user = ensureUser(userId, attrs.user_name);
      user.load = {
        entityId,
        state: stateObj?.state ?? "",
        status: attrs.status != null ? String(attrs.status) : "insufficient_data",
        zone: attrs.zone != null ? String(attrs.zone) : null,
        acuteAvg: num(attrs.acute_avg),
        chronicAvg: num(attrs.chronic_avg),
        acuteTotal: num(attrs.acute_total),
        chronicTotal: num(attrs.chronic_total),
        daysWithData: num(attrs.days_with_data),
        weeklyPrimarySets:
          attrs.weekly_primary_sets && typeof attrs.weekly_primary_sets === "object"
            ? attrs.weekly_primary_sets
            : {},
        landmarkStatus:
          attrs.landmark_status && typeof attrs.landmark_status === "object"
            ? attrs.landmark_status
            : {},
        landmarkLowGroups: Array.isArray(attrs.landmark_low_groups)
          ? attrs.landmark_low_groups.map(String)
          : [],
        deloadSuggested: !!attrs.deload_suggested,
        acuteDays: num(attrs.acute_days) ?? 7,
        chronicDays: num(attrs.chronic_days) ?? 28,
      };
    });
    return users;
  };

  const sortedUsers = (users) =>
    Array.from(users.values()).sort((a, b) => {
      if (a.named !== b.named) return a.named ? -1 : 1;
      return a.userName.localeCompare(b.userName);
    });

  class HagymLoadCard extends HTMLElement {
    constructor() {
      super();
      this._hass = null;
      this._config = {};
      this._utilsReady = false;
      this.attachShadow({ mode: "open" });
      loadHAGymCardUtils()
        .then(() => {
          this._utilsReady = true;
          this._render();
        })
        .catch(() => {
          this._utilsReady = true;
          this._render();
        });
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
      return { type: "custom:hagym-load-card" };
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
        // localStorage optional — Card funktioniert auch ohne Persistenz.
      }
    }

    _render() {
      const root = this.shadowRoot;
      if (!root) return;
      const users = collectLoadData(this._hass);
      let list = sortedUsers(users);
      const ownId = this._hass?.user?.id ? String(this._hass.user.id) : null;
      if (ownId && list.some((u) => u.userId === ownId)) list = list.filter((u) => u.userId === ownId);
      if (!list.length) {
        root.innerHTML = `
          <ha-card>
            <div class="pad">Belastungssteuerung: keine Daten (kein Load-Sensor gefunden).</div>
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
      root.innerHTML = `
        <ha-card>
          <div class="pad">
            <div class="header">
              <h2>Belastungssteuerung</h2>
              <span class="chips">${chips}</span>
            </div>
            ${this._loadHtml(selected.load)}
            <div class="footer">${esc(selected.userName)} · H3 ACWR + Volumen-Landmarks</div>
          </div>
        </ha-card>
        <style>
          .pad { padding: 16px; }
          .header { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
          h2 { margin: 0; font-size: 1.1rem; }
          .chips { display: flex; gap: 6px; flex-wrap: wrap; }
          .chip { border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff); color: var(--primary-text-color, #222); border-radius: 999px; padding: 4px 12px; cursor: pointer; }
          .chip.active { background: var(--primary-color, #03a9f4); color: white; border-color: var(--primary-color, #03a9f4); }
          .big { display: flex; align-items: baseline; gap: 12px; margin: 12px 0 4px; }
          .acwr { font-size: 2.4rem; font-weight: 700; line-height: 1; }
          .zone { padding: 3px 10px; border-radius: 999px; color: #111; font-weight: 600; }
          .bars { margin: 12px 0; }
          .bar-row { display: flex; align-items: center; gap: 8px; margin: 4px 0; font-size: 0.9rem; }
          .bar-row .lbl { width: 150px; flex-shrink: 0; }
          .track { flex: 1; height: 10px; background: var(--divider-color, #ddd); border-radius: 5px; overflow: hidden; }
          .fill { height: 100%; }
          .val { width: 60px; text-align: right; font-variant-numeric: tabular-nums; }
          .banner { margin: 10px 0; padding: 10px 12px; border-radius: 8px; background: rgba(255,179,0,.18); border: 1px solid #ffb300; }
          .muted { color: var(--secondary-text-color, #666); font-size: 0.9rem; }
          .group-row { display: flex; align-items: center; gap: 8px; margin: 4px 0; font-size: 0.9rem; }
          .group-row .gname { width: 140px; flex-shrink: 0; }
          .group-row .track { height: 8px; }
          .status { padding: 2px 8px; border-radius: 999px; color: #111; font-weight: 600; font-size: 0.8rem; }
          .footer { margin-top: 12px; font-size: 0.8rem; color: var(--secondary-text-color, #666); }
        </style>`;
      root.querySelectorAll(".chip").forEach((chip) => {
        chip.addEventListener("click", () => {
          this._setFocusUserId(chip.dataset.user || "");
          this._render();
        });
      });
    }

    _loadHtml(load) {
      if (!load || load.status !== "ok") {
        return `
          <div class="muted" style="margin-top:12px;">
            Noch nicht genug Daten für eine Belastungs-Einschätzung.
            ACWR braucht mindestens 4 Trainingstage in den letzten 28 Tagen
            (aktuell: ${load ? fmt(load.daysWithData, 0) : "–"}).
          </div>`;
      }
      const zone = ZONES[load.zone] || { label: load.zone || "–", color: "#9e9e9e" };
      const acwr = num(load.state);
      const maxAvg = Math.max(load.acuteAvg || 0, load.chronicAvg || 0, 1);
      const deload = load.deloadSuggested
        ? `<div class="banner">💤 <b>Deload-Woche empfohlen:</b> Belastung steigt, Stärke stagniert — ca. 40–60&nbsp;% Volumen genügen.</div>`
        : "";
      const groupRows = Object.entries(load.weeklyPrimarySets)
        .sort((a, b) => (num(b[1]) || 0) - (num(a[1]) || 0))
        .map(([group, count]) => {
          const status = LANDMARK_LABELS[load.landmarkStatus[group] || "below"] || LANDMARK_LABELS.below;
          const pct = Math.min(100, ((num(count) || 0) / 20) * 100);
          return `
            <div class="group-row">
              <span class="gname">${esc(group)}</span>
              <span class="track"><span class="fill" style="display:block;width:${pct}%;background:${status.color};"></span></span>
              <span class="val">${fmt(count, 0)} Sätze</span>
              <span class="status" style="background:${status.color};">${status.label}</span>
            </div>`;
        })
        .join("");
      const lowHint = load.landmarkLowGroups.length
        ? `<div class="muted">Unter Landmark (&lt; 10 primäre Sätze/Woche): ${esc(load.landmarkLowGroups.join(", "))}</div>`
        : "";
      return `
        <div class="big">
          <span class="acwr">${fmt(acwr)}</span>
          <span class="zone" style="background:${zone.color};">${esc(zone.label)}</span>
          <span class="muted">ACWR · ${fmt(load.acuteDays, 0)}d vs. ${fmt(load.chronicDays, 0)}d Tagesdurchschnitt</span>
        </div>
        ${deload}
        <div class="bars">
          <div class="bar-row">
            <span class="lbl">Akut (${fmt(load.acuteDays, 0)} Tage)</span>
            <span class="track"><span class="fill" style="display:block;width:${((load.acuteAvg || 0) / maxAvg) * 100}%;background:var(--primary-color, #03a9f4);"></span></span>
            <span class="val">${fmt(load.acuteAvg)}</span>
          </div>
          <div class="bar-row">
            <span class="lbl">Chronisch (${fmt(load.chronicDays, 0)} Tage)</span>
            <span class="track"><span class="fill" style="display:block;width:${((load.chronicAvg || 0) / maxAvg) * 100}%;background:#9e9e9e;"></span></span>
            <span class="val">${fmt(load.chronicAvg)}</span>
          </div>
        </div>
        ${groupRows ? `<div class="muted" style="margin:10px 0 4px;"><b>Primäre Sätze diese Woche</b> (Landmark 10–20)</div>${groupRows}` : ""}
        ${lowHint}
        <div class="muted">Datenbasis: ${fmt(load.daysWithData, 0)} Trainingstage im 28-Tage-Fenster.</div>`;
    }
  }

  customElements.define("hagym-load-card", HagymLoadCard);
})();
