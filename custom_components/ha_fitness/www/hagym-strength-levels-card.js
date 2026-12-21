(() => {
  // hagym-strength-levels-card — Phase 3a-Visualisierung (Lucas-Freigabe 21.12.):
  //   ① Level-Leiter (5 Sprossen pro Big-3-Muster, aktuelle Stufe leuchtet)
  //   ② Perzentil-Ring (radial, ehrlicher Caveat-Badge)
  //   ③ Meilenstein-Badges (Dekaden-Cutpoints, Level-Grenzen geflaggt)
  //   ④ Familien-Vergleich (alle humanen Lanes, Mini-Pips)
  // Alle Daten kommen aus den HAFitnessUserStrengthLevelSensor-Entities
  // (attrs.is_strength_level === true) — kein Backend-Change nötig.
  const HAGYM_CARD_VERSION = "1.0.0.0";
  const HAGYM_CARD_UTILS_URL = `/hagym_static/hagym-card-utils.js?v=${HAGYM_CARD_VERSION}`;
  const HAGYM_CARD_UTILS_FALLBACK_URL = `/hagym_static/hagym-card-utils.js`;
  const FOCUS_STORAGE_KEY = "hagym.strength-levels.focusUser";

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

  // ---------------------------------------------------------------------
  // Konstanten: Level-Werte/Farben + Muster-Reihenfolge
  // ---------------------------------------------------------------------
  const LEVEL_LABELS = { 1: "Einsteiger", 2: "Novize", 3: "Fortgeschritten", 4: "Stark", 5: "Elite" };
  const LEVEL_COLORS = { 1: "#a1887f", 2: "#78909c", 3: "#ffb300", 4: "#7e57c2", 5: "#00e5ff" };
  const PATTERN_ORDER = ["squat", "bench_press", "deadlift"];
  const PATTERN_SHORT = { squat: "Kniebeuge", bench_press: "Bankdrücken", deadlift: "Kreuzheben" };
  const RING_CIRCUMFERENCE = 2 * Math.PI * 52;

  const num = (value) => {
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  };

  // Deutsche Zahlendarstellung: integers bleibt integer, sonst 1 Nachkommastelle mit Komma.
  const fmt = (value) => {
    const n = num(value);
    if (n == null) return "–";
    if (Number.isInteger(n)) return String(n);
    return n.toFixed(1).replace(".", ",");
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

  // ---------------------------------------------------------------------
  // Datensammlung aus hass.states: alle Entities mit is_strength_level-Flag,
  // gruppiert per attrs.user_id (gleiches Muster wie die Motivation-Card,
  // inkl. named-Flag für Roh-ID-Fallback-Upgrades).
  // ---------------------------------------------------------------------
  const collectLevelData = (hass) => {
    const users = new Map();
    const ensureUser = (userId, userName) => {
      const key = String(userId);
      if (!users.has(key)) {
        users.set(key, {
          userId: key,
          userName: userName || key,
          named: !!userName,
          profileSet: false,
          profileSex: "",
          profileBirthYear: null,
          patterns: new Map(),
        });
      } else if (userName && !users.get(key).named) {
        users.get(key).userName = userName;
        users.get(key).named = true;
      }
      return users.get(key);
    };

    Object.entries(hass?.states || {}).forEach(([entityId, stateObj]) => {
      const attrs = stateObj?.attributes || {};
      if (attrs.is_strength_level !== true) return;
      const userId = attrs.user_id;
      if (userId == null || userId === "") return;
      const user = ensureUser(userId, attrs.user_name);
      const pattern = String(attrs.pattern || "");
      if (!pattern) return;

      const rawState = String(stateObj?.state ?? "");
      const level = /^\d+$/.test(rawState) ? Number(rawState) : null;
      user.patterns.set(pattern, {
        pattern,
        exerciseName: attrs.exercise_name || PATTERN_SHORT[pattern] || pattern,
        level: level != null && level >= 1 && level <= 5 ? level : null,
        levelLabel: attrs.level_label || (level != null ? LEVEL_LABELS[level] : ""),
        percentile: num(attrs.percentile),
        ratio: num(attrs.ratio),
        e1rmKg: num(attrs.e1rm_kg),
        bodyweightKg: num(attrs.bodyweight_kg),
        ageBand: attrs.age_band != null ? String(attrs.age_band) : "",
        interpolated: !!attrs.interpolated,
        nextLevel: num(attrs.next_level),
        nextGoalWeightKg: num(attrs.next_goal_weight_kg),
        milestones: Array.isArray(attrs.milestones) ? attrs.milestones : [],
        caveat: attrs.caveat != null ? String(attrs.caveat) : "",
      });
      if (attrs.profile_set) user.profileSet = true;
      if (attrs.profile_sex) user.profileSex = String(attrs.profile_sex);
      if (attrs.profile_birth_year != null && attrs.profile_birth_year !== "") {
        user.profileBirthYear = num(attrs.profile_birth_year);
      }
    });
    return users;
  };

  const patternSortKey = (pattern) => {
    const idx = PATTERN_ORDER.indexOf(pattern);
    return idx === -1 ? PATTERN_ORDER.length : idx;
  };

  const sortedPatterns = (user) =>
    Array.from(user.patterns.keys()).sort((a, b) => {
      const ka = patternSortKey(a);
      const kb = patternSortKey(b);
      if (ka !== kb) return ka - kb;
      return a.localeCompare(b);
    });

  const userAverageLevel = (user) => {
    const levels = Array.from(user.patterns.values())
      .map((p) => p.level)
      .filter((l) => l != null);
    if (!levels.length) return null;
    return levels.reduce((sum, l) => sum + l, 0) / levels.length;
  };

  // ---------------------------------------------------------------------
  // CSS
  // ---------------------------------------------------------------------
  const CSS = `
    <style>
      :host { display: block; }
      .wrap { display: flex; flex-direction: column; gap: 14px; }
      .head { display: flex; flex-direction: column; gap: 2px; }
      .title { font-size: 1.25rem; font-weight: 700; }
      .subtitle { font-size: 0.8rem; color: var(--secondary-text-color); }

      .chips { display: flex; gap: 8px; flex-wrap: wrap; }
      .chip {
        appearance: none; border: 1px solid var(--divider-color); border-radius: 999px;
        background: transparent; color: var(--primary-text-color);
        padding: 6px 14px; font-size: 0.85rem; font-weight: 600; cursor: pointer;
        transition: all 0.15s ease;
      }
      .chip:hover { border-color: var(--primary-color); }
      .chip.active {
        background: color-mix(in srgb, var(--primary-color) 16%, transparent);
        border-color: var(--primary-color); color: var(--primary-color);
      }
      .chip .avg { opacity: 0.75; font-weight: 500; font-size: 0.78rem; }

      .pattern-block {
        border: 1px solid var(--divider-color); border-radius: 12px;
        padding: 12px 14px; display: flex; flex-direction: column; gap: 10px;
      }
      .pb-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
      .pb-title { font-size: 1.02rem; font-weight: 700; }
      .pb-stats { font-size: 0.78rem; color: var(--secondary-text-color); }
      .flag {
        font-size: 0.7rem; font-weight: 600; padding: 2px 8px; border-radius: 999px;
        border: 1px solid var(--divider-color); color: var(--secondary-text-color);
      }

      /* ① Level-Leiter: 5 Sprossen, aufsteigende Balke, aktuelle Stufe leuchtet */
      .ladder { display: flex; gap: 8px; align-items: stretch; }
      .rung {
        flex: 1; display: flex; flex-direction: column; justify-content: flex-end;
        position: relative; min-height: 150px; cursor: default;
      }
      .rung .goal-tag {
        align-self: center; font-size: 0.72rem; font-weight: 700; white-space: nowrap;
        color: var(--primary-text-color); visibility: hidden; padding-bottom: 4px;
      }
      .rung.next .goal-tag { visibility: visible; }
      .rung .bar {
        border-radius: 8px 8px 3px 3px; display: flex; align-items: center; justify-content: center;
        color: #fff; font-weight: 700; font-size: 0.9rem; min-height: 26px;
        border: 1px dashed color-mix(in srgb, var(--rung-color) 40%, transparent);
        background: color-mix(in srgb, var(--rung-color) 10%, transparent);
        transition: all 0.2s ease;
      }
      .rung.passed .bar {
        background: color-mix(in srgb, var(--rung-color) 40%, transparent);
        border-style: solid; border-color: transparent;
      }
      .rung.current .bar {
        background: var(--rung-color); border-style: solid; border-color: transparent;
        box-shadow: 0 0 14px color-mix(in srgb, var(--rung-color) 65%, transparent);
      }
      .rung-name { text-align: center; font-size: 0.7rem; margin-top: 6px; color: var(--secondary-text-color); font-weight: 600; }
      .rung.current .rung-name { color: var(--primary-text-color); }

      /* ② Perzentil-Ring + ③ Meilenstein-Badges nebeneinander */
      .detail-row { display: flex; gap: 16px; align-items: center; flex-wrap: wrap; }
      .ring-box { position: relative; width: 118px; height: 118px; flex: 0 0 auto; }
      .ring-box svg { width: 100%; height: 100%; }
      .ring-bg { fill: none; stroke: var(--divider-color); stroke-width: 10; }
      .ring-fg { fill: none; stroke-width: 10; stroke-linecap: round; transition: stroke-dasharray 0.4s ease; }
      .ring-center {
        position: absolute; inset: 0; display: flex; flex-direction: column;
        align-items: center; justify-content: center; text-align: center; gap: 0;
      }
      .ring-pct { font-size: 1.05rem; font-weight: 800; line-height: 1.1; }
      .ring-lbl { font-size: 0.66rem; color: var(--secondary-text-color); font-weight: 600; max-width: 90px; }
      .milestones { display: flex; flex-direction: column; gap: 6px; flex: 1; min-width: 220px; }
      .ms-title { font-size: 0.74rem; font-weight: 700; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: 0.04em; }
      .badges { display: flex; gap: 6px; flex-wrap: wrap; }
      .badge {
        display: inline-flex; align-items: center; gap: 5px;
        padding: 4px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 600;
        border: 1px solid var(--divider-color); color: var(--primary-text-color);
      }
      .badge.boundary {
        border-color: color-mix(in srgb, var(--badge-color, var(--primary-color)) 60%, transparent);
        background: color-mix(in srgb, var(--badge-color, var(--primary-color)) 12%, transparent);
      }
      .badge.elite { border-color: #00e5ff; background: color-mix(in srgb, #00e5ff 12%, transparent); }
      .honest-note { font-size: 0.8rem; color: var(--secondary-text-color); font-style: italic; }

      /* ④ Familien-Vergleich */
      .sec-title { font-size: 0.95rem; font-weight: 700; margin-top: 4px; }
      .fam-rows { display: flex; flex-direction: column; gap: 6px; }
      .fam-row {
        display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
        border: 1px solid var(--divider-color); border-radius: 10px; padding: 8px 12px;
      }
      .fam-row.focused { border-color: var(--primary-color); }
      .fam-name { font-weight: 700; font-size: 0.88rem; min-width: 130px; }
      .fam-noprofile { font-size: 0.68rem; color: var(--secondary-text-color); font-weight: 500; }
      .fam-pips { display: flex; gap: 14px; flex-wrap: wrap; flex: 1; }
      .pip-group { display: flex; align-items: center; gap: 6px; }
      .pip-lbl { font-size: 0.7rem; color: var(--secondary-text-color); font-weight: 600; min-width: 82px; }
      .pips { display: inline-flex; gap: 3px; }
      .pip { width: 10px; height: 10px; border-radius: 50%; background: color-mix(in srgb, var(--secondary-text-color) 25%, transparent); }
      .fam-avg { font-size: 0.78rem; font-weight: 700; color: var(--secondary-text-color); min-width: 64px; text-align: right; }

      .foot { display: flex; flex-direction: column; gap: 8px; }
      .caveat { font-size: 0.74rem; color: var(--secondary-text-color); }
      details summary { cursor: pointer; font-size: 0.8rem; font-weight: 600; color: var(--secondary-text-color); }
      details p { font-size: 0.78rem; color: var(--secondary-text-color); margin: 6px 0 0; line-height: 1.45; }
      .empty { font-size: 0.85rem; color: var(--secondary-text-color); font-style: italic; }
    </style>
  `;

  // ---------------------------------------------------------------------
  // Teil-Renderer
  // ---------------------------------------------------------------------
  const ladderHtml = (bundle) => {
    if (!bundle) return "";
    const { level } = bundle;
    const rungs = [1, 2, 3, 4, 5].map((l) => {
      const color = LEVEL_COLORS[l];
      const cls = level == null ? "" : l < level ? "passed" : l === level ? "current" : "future";
      const isNext = bundle.nextLevel === l && bundle.nextGoalWeightKg != null;
      const height = 18 + l * 16; // Balkenhoehe in px: 34..98
      return `
        <div class="rung ${cls} ${isNext ? "next" : ""}" style="--rung-color:${color}" title="Level ${l}: ${LEVEL_LABELS[l]}">
          <div class="goal-tag">${isNext ? `🎯 ${fmt(bundle.nextGoalWeightKg)} kg` : "&nbsp;"}</div>
          <div class="bar" style="height:${height}px"><span>${l}</span></div>
          <div class="rung-name">${LEVEL_LABELS[l]}</div>
        </div>`;
    });
    return `<div class="ladder">${rungs.join("")}</div>`;
  };

  const ringHtml = (bundle) => {
    if (!bundle) return "";
    const color = bundle.level != null ? LEVEL_COLORS[bundle.level] : "var(--disabled-text-color, #9e9e9e)";
    const pct = bundle.percentile;
    const fillPct = pct == null ? 0 : Math.max(0, Math.min(100, pct));
    const dash = (fillPct / 100) * RING_CIRCUMFERENCE;
    const pctText = pct == null ? "–" : `${fmt(pct)}&nbsp;Perz.`;
    const lbl = bundle.levelLabel || (bundle.level != null ? LEVEL_LABELS[bundle.level] : "nicht eingestuft");
    return `
      <div class="ring-box" title="Position gegenüber dem JSAMS-Normgitter (getestete Wettkampf-Lifts)">
        <svg viewBox="0 0 120 120">
          <circle class="ring-bg" cx="60" cy="60" r="52"></circle>
          <circle class="ring-fg" cx="60" cy="60" r="52" stroke="${color}"
            stroke-dasharray="${dash.toFixed(1)} ${RING_CIRCUMFERENCE.toFixed(1)}"
            transform="rotate(-90 60 60)"></circle>
        </svg>
        <div class="ring-center">
          <div class="ring-pct">${pctText}</div>
          <div class="ring-lbl">${esc(lbl)}</div>
        </div>
      </div>`;
  };

  const milestonesHtml = (bundle) => {
    if (!bundle) return "";
    const ms = bundle.milestones || [];
    let body;
    if (!bundle.level) {
      body = `<span class="honest-note">Noch keine Einstufung — Profil + Trainingsdaten fehlen noch.</span>`;
    } else if (bundle.level >= 5) {
      body = `<span class="badge elite">🏆 Elite — oberster veroeffentlichter Cut-point erreicht</span>`;
    } else if (!ms.length) {
      body = `<span class="honest-note">Keine weiteren Cut-Punkte verfügbar.</span>`;
    } else {
      const color = LEVEL_COLORS[Math.min(5, (bundle.nextLevel || bundle.level + 1))];
      body = ms
        .map(
          (m) => `<span class="badge ${m.is_level_boundary ? "boundary" : ""}"
            style="--badge-color:${color}"
            title="Perzentil P${m.percentile} · Ratio ${fmt(m.ratio)}× KG${m.is_level_boundary ? " · Level-Grenze" : ""}">P${m.percentile}${m.is_level_boundary ? " 🎯" : ""} · ${fmt(m.weight_kg)} kg</span>`
        )
        .join("");
    }
    return `
      <div class="milestones">
        <div class="ms-title">Meilensteine (kg = Ziel-Gewicht für dieses Perzentil)</div>
        <div class="badges">${body}</div>
      </div>`;
  };

  const honestNoteHtml = (bundle, user) => {
    if (!bundle) return "";
    if (bundle.level != null) return "";
    if (!user.profileSet) {
      return `<div class="honest-note">⚠️ Noch kein Profil für diese Person (m/w + Geburtsjahr). Ohne Profil wird NICHT klassifiziert — wir raten nicht. Profil setzen: Service <code>ha_fitness.set_user_profile</code>.</div>`;
    }
    return `<div class="honest-note">Profil ✓ — aber noch keine Trainingsdaten (e1RM) für diese Übung. Sobald Sätze existieren, erscheint das Level.</div>`;
  };

  const pipsHtml = (user, pattern) => {
    const bundle = user.patterns.get(pattern);
    const level = bundle?.level ?? null;
    const color = level != null ? LEVEL_COLORS[level] : "";
    const dots = [1, 2, 3, 4, 5]
      .map((l) => `<span class="pip" ${level != null && l <= level ? `style="background:${color}"` : ""}></span>`)
      .join("");
    const label = bundle?.exerciseName || PATTERN_SHORT[pattern] || pattern;
    return `<div class="pip-group" title="${esc(label)}"><span class="pip-lbl">${esc(label)}</span><span class="pips">${dots}</span></div>`;
  };

  // ---------------------------------------------------------------------
  // Card
  // ---------------------------------------------------------------------
  class HAGymStrengthLevelsCard extends HTMLElement {
    constructor() {
      super();
      this._config = {};
      this._hass = null;
      this._focusUserId = null;
      this._lastSig = null;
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
      this._lastSig = null;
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
      return 10;
    }

    static getStubConfig() {
      return { type: "custom:hagym-strength-levels-card" };
    }

    connectedCallback() {
      if (!this.shadowRoot) this.attachShadow({ mode: "open" });
      // Event-Delegation am Shadow-Root: kein inline-onclick (Shadow-Root-Falle:
      // this.closest findet den Host nicht, wenn Handler im Host-Kontext fehlt).
      this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
      this._render();
    }

    disconnectedCallback() {
      // nichts zu bereinigen (Listener lives auf this.shadowRoot)
    }

    _allowedUsers() {
      const configured = this._config.users;
      if (Array.isArray(configured) && configured.length) {
        return new Set(configured.map((entry) => String(entry)));
      }
      return null;
    }

    _onClick(ev) {
      const target = ev.target;
      const chip = target?.closest?.("[data-focus-user]");
      if (chip) {
        this._onUserClick(chip.dataset.focusUser);
      }
    }

    _onUserClick(userId) {
      const id = String(userId);
      if (this._focusUserId === id) return;
      this._focusUserId = id;
      this._lastSig = null;
      try {
        window.localStorage?.setItem(FOCUS_STORAGE_KEY, id);
      } catch (error) {
        // Fokus bleibt zumindest sessional
      }
      this._syncPersonalScope(id);
      this._render();
    }

    // Personal-Scope folgt dem Fokus-User (wie Motivation-Card): globale
    // Auswahl bleibt konsistent für andere Cards/Automationen.
    _syncPersonalScope(userId) {
      if (!userId || !this._hass?.callService) return;
      if (this._scopeSyncedFor === userId) return;
      this._scopeSyncedFor = userId;
      Promise.resolve(
        this._hass.callService("ha_fitness", "select_user", { user_id: userId })
      ).catch((error) => {
        this._scopeSyncedFor = null;
        // eslint-disable-next-line no-console
        console.warn("HAGym strength-levels card: select_user fehlgeschlagen", error);
      });
    }

    _render() {
      if (!this._hass || !this.shadowRoot) return;
      const users = collectLevelData(this._hass);
      const allow = this._allowedUsers();
      const visible = allow
        ? new Map(Array.from(users).filter(([id]) => allow.has(id)))
        : users;

      // Fokus resolving: gespeicherter Fokus wenn vorhanden, sonst User mit
      // meisten klassifizierten Mustern (Tie → first).
      let focusId =
        this._focusUserId && visible.has(this._focusUserId) ? this._focusUserId : null;
      if (!focusId && visible.size) {
        let best = null;
        let bestCount = -1;
        for (const [id, user] of visible) {
          const count = Array.from(user.patterns.values()).filter((p) => p.level != null).length;
          if (count > bestCount) {
            bestCount = count;
            best = id;
          }
        }
        focusId = best;
      }
      this._focusUserId = focusId;

      const sig = JSON.stringify({
        focus: focusId,
        users: Array.from(visible.keys()).sort(),
        data: Array.from(visible.entries()).map(([id, user]) => [
          id,
          user.userName,
          sortedPatterns(user).map((p) => {
            const b = user.patterns.get(p);
            return [p, b.level, b.percentile, b.nextGoalWeightKg, (b.milestones || []).length];
          }),
        ]),
      });
      if (sig === this._lastSig) return;
      this._lastSig = sig;

      this.shadowRoot.innerHTML = CSS + this._bodyHtml(visible, focusId);
    }

    _bodyHtml(users, focusId) {
      if (!users.size) {
        return `
          <div class="wrap">
            <div class="head"><div class="title">💪 Stärke-Level &amp; Auto-Ziele</div></div>
            <div class="empty">Keine Stärke-Level-Sensoren gefunden. Profil anlegen: Service
            <code>ha_fitness.set_user_profile</code> (user_id, sex, birth_year).</div>
          </div>`;
      }

      const chips = Array.from(users.entries())
        .map(([id, user]) => {
          const avg = userAverageLevel(user);
          const active = id === focusId ? "active" : "";
          const avgText = avg != null ? ` <span class="avg">Ø ${fmt(Math.round(avg * 10) / 10)}</span>` : "";
          return `<button class="chip ${active}" data-focus-user="${esc(id)}">${esc(user.userName)}${avgText}</button>`;
        })
        .join("");

      const focusUser = focusId ? users.get(focusId) : null;
      const patternBlocks = focusUser
        ? sortedPatterns(focusUser)
            .map((pattern) => {
              const bundle = focusUser.patterns.get(pattern);
              const stats =
                bundle && bundle.level != null
                  ? `<span class="pb-stats">e1RM ${fmt(bundle.e1rmKg)} kg · ${fmt(bundle.ratio)}× KG · Band ${esc(bundle.ageBand || "?")}</span>`
                  : "";
              const interpFlag = bundle?.interpolated
                ? `<span class="flag" title="Normwerte für diese Zelle wurden per stückweise-linearer Interpolation aus P10/P50/P90-Ankern nährt (dokumentiert in standards.py)">ℹ️ interpoliert</span>`
                : "";
              return `
                <div class="pattern-block">
                  <div class="pb-head">
                    <span class="pb-title">${esc(bundle?.exerciseName || PATTERN_SHORT[pattern] || pattern)}</span>
                    ${stats} ${interpFlag}
                  </div>
                  ${ladderHtml(bundle)}
                  <div class="detail-row">
                    ${ringHtml(bundle)}
                    ${milestonesHtml(bundle)}
                  </div>
                  ${honestNoteHtml(bundle, focusUser)}
                </div>`;
            })
            .join("")
        : `<div class="empty">Kein Fokus-User.</div>`;

      // Familien-Vergleich: Zeilen nach Ø-Level absteigend, unklassifizierte ans Ende.
      const famRows = Array.from(users.entries())
        .map(([id, user]) => ({ id, user, avg: userAverageLevel(user) }))
        .sort((a, b) => {
          const av = a.avg ?? -1;
          const bv = b.avg ?? -1;
          if (av !== bv) return bv - av;
          return a.user.userName.localeCompare(b.user.userName);
        })
        .map(({ id, user, avg }) => {
          const pips = sortedPatterns(user).map((p) => pipsHtml(user, p)).join("");
          const avgText = avg != null ? `Ø ${fmt(Math.round(avg * 10) / 10)}` : "–";
          const focused = id === focusId ? "focused" : "";
          const noProfile = user.profileSet
            ? ""
            : ` <span class="fam-noprofile">(kein Profil)</span>`;
          return `
            <div class="fam-row ${focused}" data-focus-user="${esc(id)}" style="cursor:pointer" title="Fokus auf ${esc(user.userName)}">
              <div class="fam-name">${esc(user.userName)}${noProfile}</div>
              <div class="fam-pips">${pips}</div>
              <div class="fam-avg">${avgText}</div>
            </div>`;
        })
        .join("");

      // Caveat: einmal global (Text ist pro Bundle identisch, aber ehrlich
      // direkt aus den Sensoren ziehen).
      let caveat = "";
      for (const user of users.values()) {
        for (const bundle of user.patterns.values()) {
          if (bundle.caveat) {
            caveat = bundle.caveat;
            break;
          }
        }
        if (caveat) break;
      }

      return `
        <div class="wrap">
          <div class="head">
            <div class="title">💪 Stärke-Level &amp; Auto-Ziele</div>
            <div class="subtitle">Wissenschaftliche Einordnung nach JSAMS 2024 (van den Hoek et al., n=809.986 getestete Wettkampf-Lifts) · Level-Bänder: &lt;20 / 20–40 / 40–70 / 70–90 / ≥90 Perzentil</div>
          </div>
          <div class="chips">${chips}</div>
          ${patternBlocks}
          <div class="sec-title">👨‍👩‍👧 Familien-Vergleich</div>
          <div class="fam-rows">${famRows}</div>
          <div class="foot">
            ${caveat ? `<div class="caveat">⚠️ ${esc(caveat)}</div>` : ""}
            <details>
              <summary>Wie werden Level berechnet?</summary>
              <p>Epley-formel (identisch zum Backend) aus den besten Sätzen pro Übung → e1RM.
              e1RM / Körpergewicht = Ratio. Die Ratio wird gegen das JSAMS-2024-Normgitter
              (P10..P90, passend zu Geschlecht + Altersband) gestellt: &lt;20. Perzentil = Einsteiger,
              20–40 = Novize, 40–70 = Fortgeschritten, 70–90 = Stark, ≥90 = Elite.
              Auto-Ziele sind konservativ: Untergrenze des naechsten Level-Bandes × Körpergewicht.
              Ohne Profil oder ohne Daten bleibt der Sensor ehrlich <em>unknown</em> — es wird nicht geraten.</p>
            </details>
          </div>
        </div>`;
    }
  }

  if (!customElements.get("hagym-strength-levels-card")) {
    customElements.define("hagym-strength-levels-card", HAGymStrengthLevelsCard);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === "hagym-strength-levels-card")) {
    window.customCards.push({
      type: "hagym-strength-levels-card",
      name: "HAGym Stärke-Level Card",
      description: "Level-Leiter (5 Sprossen), Perzentil-Ring, Meilenstein-Badges und Familien-Vergleich — nach JSAMS 2024.",
      preview: true,
    });
  }

  // Utils frueh laden, damit der erste Render nicht haengen bleibt.
  loadHAGymCardUtils().catch(() => {
    // eslint-disable-next-line no-console
    console.warn("HAGymCardUtils missing. Could not load /hagym_static/hagym-card-utils.js.");
  });
})();