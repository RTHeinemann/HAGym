(() => {
  const HAGYM_CARD_VERSION = "1.0.0.3";
  const HAGYM_CARD_UTILS_URL = `/hagym_static/hagym-card-utils.js?v=${HAGYM_CARD_VERSION}`;
  const HAGYM_CARD_UTILS_FALLBACK_URL = `/hagym_static/hagym-card-utils.js`;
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

  // Epley: identisch zu Backend (strength.py estimate_1rm) und
  // hagym-strength-goals-card.js. reps<=1 => Messwert (kein Formel-Boost).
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

  const formatDateDe = (date) => {
    if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "–";
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(date.getDate())}.${pad(date.getMonth() + 1)}.${date.getFullYear()}`;
  };

  // Monday-based weekday index (Mon=0 .. Sun=6).
  const mondayIndex = (dateStr) => {
    // dateStr: "YYYY-MM-DD" — parse as local date to avoid TZ shifts.
    const parts = String(dateStr || "").split("-").map((p) => Number(p));
    if (parts.length !== 3 || parts.some((p) => !Number.isFinite(p))) return -1;
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    if (Number.isNaN(d.getTime())) return -1;
    return (d.getDay() + 6) % 7;
  };

  const addDaysToDateStr = (dateStr, delta) => {
    const parts = String(dateStr || "").split("-").map((p) => Number(p));
    if (parts.length !== 3 || parts.some((p) => !Number.isFinite(p))) return "";
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    if (Number.isNaN(d.getTime())) return "";
    d.setDate(d.getDate() + delta);
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  };

  // ---------------------------------------------------------------------
  // Datensammlung aus hass.states (gleiche Gruppirungs-Logik wie die
  // anderen HAGym-Cards: attrs.user_id Gruppierung).
  // ---------------------------------------------------------------------
  const collectUserData = (hass) => {
    const users = new Map();
    const ensureUser = (userId, userName) => {
      const key = String(userId);
      if (!users.has(key)) {
        users.set(key, {
          userId: key,
          userName: userName || key,
          // true sobald ein ECHTER Name (nicht der Roh-ID-Fallback)
          // eintrudelt — Object.entries-Reihenfolge ist Ankunfts-
          // ordnung, nicht alphabetisch, daher nicht rely-en dass
          // die erste gesehene Entity den Namen trägt.
          named: !!userName,
          goals: {}, // exercise_id -> {weight, reps, name, projection}
          current: {}, // exercise_id -> e1RM
          level: null,
          levelLabel: "",
          thresholds: null,
          regularityCv: null,
          projection: null,
        });
      } else if (userName && !users.get(key).named) {
        // Roh-ID-Fallback upgrade-n, sobald ein echter Name ankommt.
        users.get(key).userName = userName;
        users.get(key).named = true;
      }
      return users.get(key);
    };

    Object.entries(hass?.states || {}).forEach(([entityId, stateObj]) => {
      const attrs = stateObj?.attributes || {};
      const userId = attrs.user_id;
      if (!userId) return;
      const user = ensureUser(userId, attrs.user_name);
      const state = stateObj?.state;

      if (attrs.is_strength_goal === true) {
        const weight = Number(state);
        const reps = Number(attrs.target_reps);
        const exerciseId = attrs.exercise_id;
        if (Number.isFinite(weight) && exerciseId) {
          user.goals[exerciseId] = {
            exerciseId,
            weight,
            reps: Number.isFinite(reps) ? reps : null,
            name: attrs.exercise_name || exerciseId,
            projection: attrs.projection || null,
          };
        }
        return;
      }
      if (attrs.field === "estimated_1rm") {
        const current = Number(state);
        const exerciseId = attrs.exercise_id;
        if (Number.isFinite(current) && exerciseId) {
          user.current[exerciseId] = current;
        }
        return;
      }
      // Coaching-Datenlage-Sensor: level_label + thresholds markieren ihn.
      if (attrs.level_label && attrs.thresholds) {
        const level = Number(state);
        if (Number.isFinite(level)) user.level = level;
        user.levelLabel = String(attrs.level_label || "");
        user.thresholds = attrs.thresholds || null;
        user.regularityCv =
          attrs.regularity_cv != null ? Number(attrs.regularity_cv) : null;
        user.projection = attrs.projection || null;
      }
    });

    return users;
  };

  // Persönliche Tagesstatistik (days-Array) des aktuellen Personal-Users.
  const collectPersonalDays = (hass) => {
    const entityId = utils.findDefaultDailyMetricEntity
      ? utils.findDefaultDailyMetricEntity(hass, "hagym")
      : "";
    if (!entityId) return null;
    const stateObj = hass?.states?.[entityId];
    const attrs = stateObj?.attributes || {};
    const days = Array.isArray(attrs.days) ? attrs.days : [];
    return { entityId, userId: attrs.user_id || null, days };
  };

  // Heatmap-Werte: letzte `weeks` Wochen, Montag-start, Intensität nach Sätzen.
  const buildHeatmapModel = (days, weeks) => {
    if (!Array.isArray(days) || days.length === 0) return null;
    const totalCells = Math.max(1, weeks) * 7;
    const slice = days.slice(-totalCells);
    const firstIdx = mondayIndex(slice[0]?.date);
    const lead = firstIdx >= 0 ? firstIdx : 0;
    const cells = [];
    for (let i = 0; i < lead; i += 1) cells.push(null);
    slice.forEach((day, idx) => {
      const entries = Number(day?.entry_count ?? 0);
      const workouts = Number(day?.workout_count ?? 0);
      let level = 0;
      if (entries > 0 || workouts > 0) {
        if (entries >= 10) level = 3;
        else if (entries >= 5) level = 2;
        else level = 1;
      }
      cells.push({
        date: day?.date || "",
        level,
        entries,
        workouts,
        isToday: idx === slice.length - 1,
      });
    });
    // Streaks über das vollständige Fenster (nicht nur den Slice-Rest).
    let currentStreak = 0;
    for (let i = cells.length - 1; i >= 0; i -= 1) {
      const c = cells[i];
      if (!c) break;
      if (c.level > 0) currentStreak += 1;
      else break;
    }
    // Heute noch untrainiert? Dann Serie bis gestern zählen (GitHub-Logik).
    if (currentStreak === 0 && cells.length && cells[cells.length - 1]?.level === 0) {
      for (let i = cells.length - 2; i >= 0; i -= 1) {
        const c = cells[i];
        if (!c) break;
        if (c.level > 0) {
          currentStreak += 1;
        } else break;
      }
    }
    let longestStreak = 0;
    let run = 0;
    cells.forEach((c) => {
      if (c && c.level > 0) {
        run += 1;
        if (run > longestStreak) longestStreak = run;
      } else {
        run = 0;
      }
    });
    return { cells, currentStreak, longestStreak };
  };

  // Wochen-Vergleich: diese Woche (Mo..So) vs.Vorwoche aus dem days-Array.
  const buildWeekCompare = (days) => {
    if (!Array.isArray(days) || days.length === 0) return null;
    const todayStr = days[days.length - 1]?.date || "";
    if (!todayStr) return null;
    const todayIdx = mondayIndex(todayStr);
    if (todayIdx < 0) return null;
    const thisMonday = addDaysToDateStr(todayStr, -todayIdx);
    const lastMonday = addDaysToDateStr(thisMonday, -7);
    const lastSunday = addDaysToDateStr(thisMonday, -1);
    const sum = (from, to) => {
      let workouts = 0;
      let entries = 0;
      let volume = 0;
      days.forEach((d) => {
        const date = d?.date || "";
        if (date >= from && date <= to) {
          workouts += Number(d?.workout_count ?? 0);
          entries += Number(d?.entry_count ?? 0);
          volume += Number(d?.total_strength_volume_kg ?? 0);
        }
      });
      return { workouts, entries, volume };
    };
    const thisWeek = sum(thisMonday, addDaysToDateStr(thisMonday, 6));
    const lastWeek = sum(lastMonday, lastSunday);
    return { thisWeek, lastWeek, thisMonday };
  };

  const FOCUS_STORAGE_KEY = "hagym.motivation.focusUser";

  const STYLE_HTML = `
    <style>
      :host { display: block; }
      ha-card { padding: 16px; }
      .hint {
        padding: 12px 14px;
        border-radius: 14px;
        background: color-mix(in srgb, var(--secondary-text-color) 10%, transparent);
        color: var(--secondary-text-color);
        font-size: 0.9rem;
      }
      .head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        flex-wrap: wrap;
        margin-bottom: 12px;
      }
      .title { font-size: 1.05rem; font-weight: 700; }
      .users { display: flex; gap: 6px; flex-wrap: wrap; }
      .user-chip {
        border: 1px solid var(--divider-color);
        background: transparent;
        color: var(--primary-text-color);
        border-radius: 999px;
        padding: 4px 12px;
        font-size: 0.8rem;
        font-weight: 600;
        cursor: pointer;
      }
      .user-chip.active {
        background: color-mix(in srgb, var(--primary-color) 16%, transparent);
        border-color: var(--primary-color);
        color: var(--primary-color);
      }
      .section { margin-top: 16px; }
      .section-head {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: 10px;
        flex-wrap: wrap;
        margin-bottom: 8px;
      }
      .section-title { font-size: 0.86rem; font-weight: 700; letter-spacing: 0.02em; }
      .section-sub { font-size: 0.78rem; color: var(--secondary-text-color); }
      /* Heatmap */
      .heatmap-wrap { display: flex; gap: 10px; align-items: flex-start; }
      .heatmap {
        display: grid;
        grid-template-rows: repeat(7, 15px);
        grid-auto-flow: column;
        grid-auto-columns: 15px;
        gap: 4px;
      }
      .hm-cell { width: 15px; height: 15px; border-radius: 4px; background: color-mix(in srgb, var(--secondary-text-color) 12%, transparent); }
      .hm-cell.l1 { background: color-mix(in srgb, var(--success-color, #4caf50) 30%, transparent); }
      .hm-cell.l2 { background: color-mix(in srgb, var(--success-color, #4caf50) 60%, transparent); }
      .hm-cell.l3 { background: var(--success-color, #4caf50); }
      .hm-cell.today { outline: 2px solid var(--primary-color); outline-offset: 1px; }
      .hm-empty { width: 15px; height: 15px; }
      .hm-legend { display: flex; flex-direction: column; gap: 4px; font-size: 0.72rem; color: var(--secondary-text-color); }
      .streak-line { margin-top: 8px; font-size: 0.82rem; color: var(--secondary-text-color); }
      /* Rings */
      .rings { display: flex; gap: 16px; flex-wrap: wrap; }
      .ring-box { text-align: center; width: 118px; }
      .donut { width: 92px; height: 92px; border-radius: 50%; margin: 0 auto; position: relative; }
      .donut .hole {
        position: absolute; inset: 9px; border-radius: 50%;
        background: var(--card-background-color, #fff);
        display: flex; align-items: center; justify-content: center;
        font-size: 0.95rem; font-weight: 700;
      }
      .ring-box.done .donut .hole { color: var(--success-color, #4caf50); }
      .ring-lbl { margin-top: 6px; font-size: 0.8rem; font-weight: 600; }
      .ring-eta { font-size: 0.74rem; color: var(--secondary-text-color); }
      /* Ladder */
      .ladder { display: flex; gap: 8px; }
      .lstep {
        flex: 1; text-align: center; padding: 8px 6px; border-radius: 10px;
        border: 1px solid var(--divider-color);
        font-size: 0.8rem; color: var(--secondary-text-color);
      }
      .lstep.done { border-color: var(--success-color, #4caf50); color: var(--success-color, #4caf50); }
      .lstep.now {
        border-color: var(--primary-color); color: var(--primary-text-color);
        font-weight: 700; background: color-mix(in srgb, var(--primary-color) 10%, transparent);
      }
      .lstep small { display: block; font-weight: 400; font-size: 0.72rem; margin-top: 2px; }
      .ladder-hint { margin-top: 8px; font-size: 0.8rem; color: var(--secondary-text-color); }
      /* Chips + Badges */
      .chips { display: flex; gap: 8px; flex-wrap: wrap; }
      .chip {
        padding: 5px 12px; border-radius: 999px; font-size: 0.78rem; font-weight: 600;
        border: 1px solid var(--divider-color); color: var(--secondary-text-color);
      }
      .chip.up { color: var(--success-color, #4caf50); border-color: color-mix(in srgb, var(--success-color, #4caf50) 55%, transparent); background: color-mix(in srgb, var(--success-color, #4caf50) 10%, transparent); }
      .chip.down { color: #e53935; border-color: color-mix(in srgb, #e53935 55%, transparent); background: color-mix(in srgb, #e53935 10%, transparent); }
      .badges { display: flex; gap: 8px; flex-wrap: wrap; }
      .badge {
        display: inline-flex; align-items: center; gap: 6px;
        padding: 5px 12px; border-radius: 10px; font-size: 0.78rem; font-weight: 600;
        border: 1px solid var(--divider-color);
      }
      .badge.locked { opacity: 0.38; filter: grayscale(1); }
      .badge .em { font-size: 1rem; }
    </style>
  `;

  class HAGymMotivationCard extends HTMLElement {
    constructor() {
      super();
      this._config = {};
      this._hass = null;
      this._focusUserId = null;
      this._renderKey = null;
      this._scopeSyncedFor = null;
      try {
        const saved = window.localStorage?.getItem(FOCUS_STORAGE_KEY);
        if (saved) this._focusUserId = saved;
      } catch (error) {
        // localStorage blockiert (Privatmodus etc.) — Fokus bleibt sessional.
      }
    }

    setConfig(config) {
      this._config = config || {};
      this._renderKey = null;
      this._render();
    }

    set hass(hass) {
      this._hass = hass;
      this._render();
    }

    get hass() {
      return this._hass;
    }

    getCardSize() {
      return 6;
    }

    static getStubConfig() {
      return { type: "custom:hagym-motivation-card" };
    }

    _allowedUsers() {
      const configured = this._config.users;
      if (Array.isArray(configured) && configured.length) {
        return new Set(configured.map((entry) => String(entry)));
      }
      return null;
    }

    _heatmapWeeks() {
      const raw = Number(this._config.heatmap_weeks);
      if (Number.isFinite(raw) && raw >= 4 && raw <= 26) return Math.round(raw);
      return 12;
    }

    _onUserClick(userId) {
      const id = String(userId);
      this._focusUserId = id;
      this._renderKey = null;
      try {
        window.localStorage?.setItem(FOCUS_STORAGE_KEY, id);
      } catch (error) {
        // egal: Fokus bleibt zumindest sessional
      }
      this._syncPersonalScope(id);
      this._render();
    }

    // Der Personal-Scope (Tagesstatistik/Wochen) folgt dem Fokus-User:
    // select_user setzt den globalen Scope, danach passt die Heatmap.
    _syncPersonalScope(userId) {
      if (!userId || !this._hass?.callService) return;
      if (this._scopeSyncedFor === userId) return;
      this._scopeSyncedFor = userId;
      Promise.resolve(
        this._hass.callService("ha_fitness", "select_user", { user_id: userId })
      ).catch((error) => {
        this._scopeSyncedFor = null;
        // eslint-disable-next-line no-console
        console.warn("HAGym motivation card: select_user fehlgeschlagen", error);
      });
    }

    _render() {
      if (!this._hass) return;
      const users = collectUserData(this._hass);
      const allowed = this._allowedUsers();
      const ownId = this._hass?.user?.id ? String(this._hass.user.id) : null;
      const visibleUsers = (ownId && users.has(ownId) ? [users.get(ownId)] :
        Array.from(users.values()).filter((user) => !allowed || allowed.has(user.userId)))
        .sort((a, b) => a.userName.localeCompare(b.userName, "de"));

      const personal = collectPersonalDays(this._hass);

      // Fokus-User: gespeicherte Wahl > Personal-Scope > erster User.
      let focusUserId = null;
      if (this._focusUserId && users.has(this._focusUserId)) {
        focusUserId = this._focusUserId;
      } else if (personal?.userId && users.has(personal.userId)) {
        focusUserId = personal.userId;
      } else if (visibleUsers.length) {
        focusUserId = visibleUsers[0].userId;
      }
      if (focusUserId) this._syncPersonalScope(focusUserId);
      const focusUser = focusUserId ? users.get(focusUserId) : null;

      // Render-Key: nur neu bauen, wenn sich Relevantes geändert hat.
      const keyParts = [
        getUtils() ? "u1" : "u0",
        focusUserId || "",
        visibleUsers.length,
        personal?.days?.length ?? 0,
        personal?.days?.length ? JSON.stringify(personal.days[personal.days.length - 1] || {}) : "",
        focusUser?.level ?? "",
        Object.keys(focusUser?.goals || {}).length,
        Object.entries(focusUser?.goals || {})
          .map(([id, g]) => `${id}:${g.weight}x${g.reps}:${g.projection?.status || ""}`)
          .join(","),
        Object.entries(focusUser?.current || {}).map(([id, v]) => `${id}:${v}`).join(","),
        this._heatmapWeeks(),
      ];
      const key = keyParts.join("|");
      if (key === this._renderKey) return;
      this._renderKey = key;

      const weeks = this._heatmapWeeks();
      const heatmap = focusUser ? buildHeatmapModel(personal?.days || [], weeks) : null;
      const weekCompare = focusUser ? buildWeekCompare(personal?.days || []) : null;

      const scopePending =
        focusUserId != null && personal?.userId != null && personal.userId !== focusUserId;
      const bodyHtml = this._bodyHtml({
        visibleUsers,
        focusUserId,
        focusUser,
        heatmap,
        weekCompare,
        weeks,
        scopePending,
      });

      if (!this.shadowRoot) this.attachShadow({ mode: "open" });
      this.shadowRoot.innerHTML = `${STYLE_HTML}<ha-card>${bodyHtml}</ha-card>`;
      // Eingebettete Muscle Body Map: Fokus + hass vom Eltern-Element
      // uebergeben (Shadow-DOM-Kinder erhalten hass nicht automatisch von HA).
      const mapCard = this.shadowRoot.querySelector("hagym-muscle-map-card");
      if (mapCard && this._hass) {
        mapCard.embedded = true;
        mapCard.focusUserId = focusUserId || null;
        mapCard.hass = this._hass;
      }
      this._bindShadowEvents();
    }

    _bindShadowEvents() {
      if (!this.shadowRoot) return;
      this.shadowRoot.querySelectorAll("[data-hagym-user]").forEach((el) => {
        el.addEventListener("click", () => {
          const userId = el.getAttribute("data-hagym-user");
          if (userId) this._onUserClick(userId);
        });
      });
    }

    _bodyHtml(ctx) {
      const { visibleUsers, focusUserId, focusUser, heatmap, weekCompare, weeks, scopePending } = ctx;
      const escapeHtml = utils.escapeHtml
        ? utils.escapeHtml
        : (value) => String(value ?? "");
      const title = escapeHtml(this._config.title || "Motivation");

      const chipsHtml =
        visibleUsers.length > 1
          ? `<div class="users">${visibleUsers
              .map(
                (user) => `
                  <button class="user-chip${user.userId === focusUserId ? " active" : ""}"
                          data-hagym-user="${escapeHtml(user.userId)}" type="button">
                    ${escapeHtml(user.userName)}
                  </button>`
              )
              .join("")}</div>`
          : "";

      if (!focusUser) {
        return `
          <div class="head"><div class="title">${title}</div></div>
          <div class="hint">Noch keine HAGym-Daten gefunden. Training per Chat loggen oder
          Service ha_fitness.save_set nutzen — dann erscheint hier das Motivations-Board.</div>`;
      }

      const userName = escapeHtml(focusUser.userName);
      const heatmapHtml = scopePending
        ? `
          <div class="section">
            <div class="section-head"><div class="section-title">KONSISTENZ</div></div>
            <div class="hint">Scope wird gewechselt… einen Moment.</div>
          </div>`
        : this._heatmapHtml(heatmap, weeks, userName);
      const ringsHtml = this._ringsHtml(focusUser);
      const ladderHtml = this._ladderHtml(focusUser);
      const compareHtml = this._compareHtml(weekCompare);
      const badgesHtml = this._badgesHtml({ focusUser, heatmap, weekCompare, weeks });

      return `
        <div class="head">
          <div class="title">🏋️ ${userName}</div>
          ${chipsHtml}
        </div>
        ${heatmapHtml}
        <hagym-muscle-map-card></hagym-muscle-map-card>
        ${ringsHtml}
        ${ladderHtml}
        ${compareHtml}
        ${badgesHtml}`;
    }

    _heatmapHtml(heatmap, weeks, userName) {
      if (!heatmap) {
        return `
          <div class="section">
            <div class="section-head"><div class="section-title">KONSISTENZ</div></div>
            <div class="hint">Keine Tagesstatistik verfügbar.</div>
          </div>`;
      }
      const cellsHtml = heatmap.cells
        .map((cell) => {
          if (!cell) return `<div class="hm-empty"></div>`;
          const cls = cell.level > 0 ? ` l${cell.level}` : "";
          const today = cell.isToday ? " today" : "";
          const tip = cell.date
            ? `${cell.date}: ${cell.entries} Einträge, ${cell.workouts} Workout(s)`
            : "";
          return `<div class="hm-cell${cls}${today}" title="${tip}"></div>`;
        })
        .join("");
      return `
        <div class="section">
          <div class="section-head">
            <div class="section-title">KONSISTENZ — letzte ${weeks} Wochen</div>
            <div class="section-sub">Reihe nicht reißen lassen 🔥</div>
          </div>
          <div class="heatmap-wrap">
            <div class="heatmap">${cellsHtml}</div>
            <div class="hm-legend">
              <span><span class="hm-cell" style="display:inline-block;vertical-align:-2px"></span> Ruhe</span>
              <span><span class="hm-cell l1" style="display:inline-block;vertical-align:-2px"></span> leicht</span>
              <span><span class="hm-cell l2" style="display:inline-block;vertical-align:-2px"></span> mittel</span>
              <span><span class="hm-cell l3" style="display:inline-block;vertical-align:-2px"></span> hart</span>
            </div>
          </div>
          <div class="streak-line">🔥 Aktuelle Serie: <b>${heatmap.currentStreak}</b> Tag(e) · Länge: <b>${heatmap.longestStreak}</b> Tag(e)</div>
        </div>`;
    }

    _ringsHtml(focusUser) {
      const goalIds = Object.keys(focusUser.goals).sort((a, b) => {
        const nameA = focusUser.goals[a]?.name || a;
        const nameB = focusUser.goals[b]?.name || b;
        return nameA.localeCompare(nameB, "de");
      });
      if (!goalIds.length) {
        return `
          <div class="section">
            <div class="section-head"><div class="section-title">STÄRKE-ZIELE</div></div>
            <div class="hint">Noch kein Stärke-Ziel gesetzt. Per Card „Stärke-Ziele“ oder Service
            ha_fitness.save_strength_goal (exercise, target_weight, target_reps) setzen.</div>
          </div>`;
      }
      const rings = goalIds
        .map((exerciseId) => {
          const goal = focusUser.goals[exerciseId];
          const projection = goal.projection || {};
          const required =
            Number(projection.required_e1rm) ||
            epley(goal.weight, goal.reps) ||
            null;
          const current = focusUser.current[exerciseId];
          const status = projection.status || null;
          const achieved = status === "achieved" || (required != null && current != null && current >= required);
          let pct = 0;
          if (required != null && current != null) {
            pct = Math.max(0, Math.min(100, (current / required) * 100));
          }
          const fill = achieved ? 100 : pct;
          const fillDeg = (fill / 100) * 360;
          const successColor = "var(--success-color, #4caf50)";
          const trackColor = "color-mix(in srgb, var(--secondary-text-color) 14%, transparent)";
          const donutBg = `conic-gradient(${successColor} 0deg ${fillDeg}deg, ${trackColor} ${fillDeg}deg 360deg)`;
          const centerLabel = achieved ? "✓" : `${Math.round(pct)}%`;

          let etaText = "";
          if (achieved) {
            etaText = "erreicht 🎉";
          } else if (status === "data_thin") {
            etaText = "zu wenig Daten — regelmäßig loggen";
          } else if (Number.isFinite(Number(projection.weeks_until_goal))) {
            const wks = Number(projection.weeks_until_goal);
            if (projection.long_horizon === true || wks > 52) {
              etaText = "> 1 Jahr — langer Weg";
            } else if (wks <= 0) {
              etaText = "bald ✓";
            } else {
              const today = new Date();
              const eta = new Date(today.getTime() + wks * 7 * 86400000);
              etaText = `voraussichtlich ${formatDateDe(eta)}`;
            }
          } else if (Number.isFinite(Number(projection.sessions_until_goal))) {
            etaText = `noch ${projection.sessions_until_goal} TE`;
          } else {
            etaText = "noch keine Projektion";
          }

          const goalLabel = goal.reps
            ? `${formatKg(goal.weight)} kg × ${goal.reps}`
            : `${formatKg(goal.weight)} kg`;
          return `
            <div class="ring-box${achieved ? " done" : ""}">
              <div class="donut" style="background:${donutBg}">
                <div class="hole">${centerLabel}</div>
              </div>
              <div class="ring-lbl">${escapeHtmlLocal(goal.name)} ${goalLabel}</div>
              <div class="ring-eta">${etaText}</div>
            </div>`;
        })
        .join("");
      return `
        <div class="section">
          <div class="section-head">
            <div class="section-title">STÄRKE-ZIELE</div>
            <div class="section-sub">e1RM-Fortschritt zum Ziel</div>
          </div>
          <div class="rings">${rings}</div>
        </div>`;
    }

    _ladderHtml(focusUser) {
      if (focusUser.level == null) {
        return `
          <div class="section">
            <div class="section-head"><div class="section-title">DATENLAGE</div></div>
            <div class="hint">Noch keine Datenlage-Bestimmung.</div>
          </div>`;
      }
      const level = focusUser.level;
      const steps = [1, 2, 3].map((n) => {
        let cls = "lstep";
        if (level > n) cls += " done";
        else if (level === n) cls += " now";
        const mark = level > n ? "✓" : level === n ? "●" : "○";
        let sub = "";
        if (n === 1) sub = "Datenlage";
        if (n === 2) sub = "gute Datenlage";
        if (n === 3) sub = "lange Datenlage + Profil";
        return `<div class="${cls}">L${n} ${mark}<small>${sub}</small></div>`;
      }).join("");
      const projection = focusUser.projection || {};
      const message = projection.message_de || "";
      const cvPart =
        focusUser.regularityCv != null && Number.isFinite(focusUser.regularityCv)
          ? ` <span class="section-sub">(CV ${focusUser.regularityCv.toFixed(2)})</span>`
          : "";
      const hintHtml = message
        ? `<div class="ladder-hint">${message}${cvPart}</div>`
        : "";
      return `
        <div class="section">
          <div class="section-head">
            <div class="section-title">DATENLAGE —LEVEL ${level}</div>
          </div>
          <div class="ladder">${steps}</div>
          ${hintHtml}
        </div>`;
    }

    _compareHtml(weekCompare) {
      if (!weekCompare) return "";
      const { thisWeek, lastWeek } = weekCompare;
      const deltaChip = (label, current, previous, unit = "") => {
        const diff = current - previous;
        let cls = "chip";
        let arrow = "=";
        if (diff > 0) { cls += " up"; arrow = "▲"; }
        else if (diff < 0) { cls += " down"; arrow = "▼"; }
        const value = unit === "kg" ? formatKg(current) : String(current);
        return `<span class="${cls}">${label} ${value}${unit ? " " + unit : ""} ${arrow} ${diff >= 0 ? "+" : ""}${unit === "kg" ? formatKg(diff) : diff}</span>`;
      };
      const hasData =
        thisWeek.workouts > 0 || lastWeek.workouts > 0 || thisWeek.entries > 0 || lastWeek.entries > 0;
      if (!hasData) return "";
      const chips = [
        deltaChip("Einheiten", thisWeek.workouts, lastWeek.workouts),
        deltaChip("Sätze", thisWeek.entries, lastWeek.entries),
        deltaChip("Volumen", thisWeek.volume, lastWeek.volume, "kg"),
      ].join("");
      const mondayLabel = (() => {
        const parts = String(weekCompare.thisMonday || "").split("-").map(Number);
        if (parts.length === 3 && parts.every((n) => Number.isFinite(n))) {
          return formatDateDe(new Date(parts[0], parts[1] - 1, parts[2]));
        }
        return weekCompare.thisMonday;
      })();
      return `
        <div class="section">
          <div class="section-head">
            <div class="section-title">Diese Woche vs. letzte</div>
            <div class="section-sub">Seit ${mondayLabel}</div>
          </div>
          <div class="chips">${chips}</div>
        </div>`;
    }

    _badgesHtml({ focusUser, heatmap, weekCompare, weeks }) {
      const level = focusUser.level ?? 0;
      const achievedGoals = Object.values(focusUser.goals).filter((goal) => {
        const projection = goal.projection || {};
        if (projection.status === "achieved") return true;
        const required =
          Number(projection.required_e1rm) || epley(goal.weight, goal.reps) || null;
        const current = focusUser.current[goalExerciseIdOf(goal)];
        return required != null && current != null && current >= required;
      }).length;
      const workoutsWindow = heatmap
        ? heatmap.cells.reduce((sum, cell) => sum + (cell?.workouts || 0), 0)
        : 0;
      const badges = [
        {
          em: "🔥",
          label:
            (heatmap?.currentStreak || 0) > 0
              ? `${heatmap.currentStreak}er-Serie`
              : "Noch keine Serie",
          unlocked: (heatmap?.currentStreak || 0) > 0,
        },
        { em: "🏆", label: `${achievedGoals} Ziel(e) erreicht`, unlocked: achievedGoals > 0 },
        { em: "⭐", label: "Datenlage Level 3", unlocked: level >= 3 },
        {
          em: "💪",
          label: `${workoutsWindow} Workouts (${weeks} Wochen)`,
          unlocked: workoutsWindow > 0,
        },
      ];
      const html = badges
        .map((badge) => {
          const cls = badge.unlocked ? "badge" : "badge locked";
          return `<span class="${cls}"><span class="em">${badge.em}</span>${badge.label}</span>`;
        })
        .join("");
      return `
        <div class="section">
          <div class="section-head"><div class="section-title">MEILENSTEINE</div></div>
          <div class="badges">${html}</div>
        </div>`;
    }
  }

  // Hilfsfunktionen, die in _ringsHtml/_badgesHtml gebraucht werden.
  const escapeHtmlLocal = (value) => {
    const text = String(value ?? "");
    if (utils.escapeHtml) return utils.escapeHtml(text);
    return text
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  };
  const goalExerciseIdOf = (goal) => goal.exerciseId || null;

  if (!customElements.get("hagym-motivation-card")) {
    customElements.define("hagym-motivation-card", HAGymMotivationCard);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === "hagym-motivation-card")) {
    window.customCards.push({
      type: "hagym-motivation-card",
      name: "HAGym Motivation Card",
      description: "Motivations-Board: Konsistenz-Heatmap, Ziel-Ringe, Datenlage-Leiter, Wochen-Vergleich, Meilensteine.",
      preview: true,
    });
  }

  // Utils früh laden, damit der erste Render nicht hängen bleibt.
  loadHAGymCardUtils().catch(() => {
    // eslint-disable-next-line no-console
    console.warn(missingUtilsMessage);
  });
})();