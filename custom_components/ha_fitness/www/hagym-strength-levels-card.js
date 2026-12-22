(() => {
  // hagym-strength-levels-card — Phase 3a-Visualisierung (Lucas-Feedback 21.12. 14:08:
  // „unübersichtlich + Ziele übertrieben, ich werde kein Wettkämpfer").
  // v1.1.0: statt 5-Sprossen-Leiter + Badge-Wand jetzt EINE Progressions-Leiter pro
  // Muster (Lucas-Sketch): aktuell → 4 kurze Zwischenziele (geometrische Stufen,
  // gleiche Kraft-Distanz zueinander) → 🏆 Meilenstein (Level-Grenze) + Funfact-Zeile.
  // Die JSAMS-Normen bleiben ehrlicher Hintergrund (Caveat + Perzentil-Chip), werden
  // aber nicht mehr als Zielwand verkauft.
  //   ① Progressions-Leiter (Zwischenziele + Meilenstein)
  //   ② Funfacts (persönlich, ehrlich berechnet: KG-Multiple, Familien-Rang,
  //      Perzentil-Aussage nur wenn ≥50)
  //   ③ Familien-Vergleich (Mini-Pips)
  // Alle Daten aus den HAFitnessUserStrengthLevelSensor-Entities — kein Backend-Change.
  const HAGYM_CARD_VERSION = "1.2.0";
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
  // Konstanten
  // ---------------------------------------------------------------------
  const LEVEL_LABELS = { 1: "Einsteiger", 2: "Novize", 3: "Fortgeschritten", 4: "Stark", 5: "Elite" };
  const LEVEL_COLORS = { 1: "#a1887f", 2: "#78909c", 3: "#ffb300", 4: "#7e57c2", 5: "#00e5ff" };
  // Level-Grenzen-Perzentil je nächstem Level (für Meilenstein-Funfact)
  const BOUNDARY_PCT = { 2: 20, 3: 40, 4: 70, 5: 90 };
  const PATTERN_ORDER = ["squat", "bench_press", "deadlift"];
  const PATTERN_SHORT = { squat: "Kniebeuge", bench_press: "Bankdrücken", deadlift: "Kreuzheben" };
  const ZWISCHEN_ANZAHL = 4; // Lucas-Sketch: ~4 Zwischenziele zwischen Meilensteinen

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

  // Zielgewichte auf 0,5 kg runden (hübsch + erreichbar, nicht Schein-Präzision)
  const round05 = (value) => Math.round(value * 2) / 2;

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
  // gruppiert per attrs.user_id (Muster wie Motivation-Card, inkl. named-Flag).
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
        caveat: attrs.caveat != null ? String(attrs.caveat) : "",
        // Phase 3a.1: persönliche-Historie-Funfacts aus dem Backend.
        historyFunfacts: Array.isArray(attrs.history_funfacts)
          ? attrs.history_funfacts.map(String)
          : [],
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

  // Familien-Rang für ein Muster: 1 = bestes Level unter allen Lanes.
  const familyRank = (users, pattern, userId) => {
    const levels = [];
    for (const [id, user] of users) {
      const bundle = user.patterns.get(pattern);
      if (bundle?.level != null) levels.push({ id, level: bundle.level });
    }
    if (levels.length < 2) return null;
    levels.sort((a, b) => b.level - a.level);
    const idx = levels.findIndex((entry) => entry.id === String(userId));
    return { rank: idx + 1, total: levels.length, best: levels[0].level };
  };

  // ---------------------------------------------------------------------
  // Progressions-Leiter (Lucas-Sketch): aktuell → ZWISCHEN_ANZAHL Zwischenziele
  // (geometrische Stufen zwischen aktuellem e1RM und Meilenstein = gleiche
  // Kraft-Distanz, kurz gehalten) → 🏆 Meilenstein (Level-Grenze).
  // ---------------------------------------------------------------------
  const buildPath = (bundle) => {
    if (!bundle) return [];
    const current = bundle.e1rmKg;
    const milestone = bundle.nextGoalWeightKg;
    if (current == null || current <= 0) return [];
    if (milestone == null || milestone <= current) {
      // Elite oder keine Daten: nur der Startpunkt — ehrlich, kein Ziel erfinden.
      return [{ kind: "start", kg: current }];
    }
    const factor = Math.pow(milestone / current, 1 / (ZWISCHEN_ANZAHL + 1));
    const nodes = [{ kind: "start", kg: current }];
    for (let i = 1; i <= ZWISCHEN_ANZAHL; i++) {
      nodes.push({ kind: "zwischen", kg: round05(current * Math.pow(factor, i)) });
    }
    nodes.push({ kind: "meilenstein", kg: milestone, level: bundle.nextLevel });
    return nodes;
  };

  // Funfacts pro Muster — persönlich + ehrlich berechnet, nichts erfunden.
  const buildFunfacts = (users, userId, bundle) => {
    const facts = [];
    if (!bundle) return facts;
    if (bundle.ratio != null) {
      facts.push(`Dein e1RM ist heute ${fmt(bundle.ratio)}× dein Körpergewicht.`);
    }
    // Phase 3a.1: Backend-Funfacts (seit erstem Trainingstag, persönliche Bestserie).
    for (const fact of bundle.historyFunfacts || []) {
      if (fact) facts.push(fact);
    }
    const rank = familyRank(users, bundle.pattern, userId);
    if (rank) {
      if (rank.rank === 1) {
        facts.push(`Familien-Spitzenreiter bei ${bundle.exerciseName} (Level ${rank.best}).`);
      } else {
        facts.push(`Im Familien-Rang ${rank.rank}/${rank.total} bei ${bundle.exerciseName} — aufholen ist ein Spiel.`);
      }
    }
    if (bundle.percentile != null && bundle.percentile >= 50) {
      facts.push(`Stärker als ${Math.round(bundle.percentile)}% des JSAMS-Referenz-Publikums.`);
    }
    if (bundle.nextLevel != null && BOUNDARY_PCT[bundle.nextLevel] != null) {
      facts.push(`Meilenstein Level ${bundle.nextLevel}: dann stärker als ${BOUNDARY_PCT[bundle.nextLevel]}% des Referenz-Publikums.`);
    }
    return facts;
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
      .level-pill {
        font-size: 0.72rem; font-weight: 700; padding: 3px 10px; border-radius: 999px;
        color: #fff; background: var(--pill-color, var(--secondary-text-color));
      }
      .pb-stats { font-size: 0.78rem; color: var(--secondary-text-color); }
      .flag {
        font-size: 0.7rem; font-weight: 600; padding: 2px 8px; border-radius: 999px;
        border: 1px solid var(--divider-color); color: var(--secondary-text-color);
      }

      /* ① Progressions-Leiter: Knoten in einer Zeile, dazwischen Linien */
      .path { display: flex; align-items: center; gap: 0; flex-wrap: wrap; row-gap: 8px; }
      .node {
        display: flex; flex-direction: column; align-items: center; gap: 4px;
        min-width: 62px; position: relative;
      }
      .node .dot {
        width: 34px; height: 34px; border-radius: 50%; display: flex; align-items: center;
        justify-content: center; font-size: 0.8rem; font-weight: 700; color: #fff;
        border: 2px dashed color-mix(in srgb, var(--node-color) 45%, transparent);
        background: color-mix(in srgb, var(--node-color) 10%, transparent);
        transition: all 0.2s ease;
      }
      .node.done .dot {
        border-style: solid; border-color: transparent;
        background: color-mix(in srgb, var(--node-color) 45%, transparent);
      }
      .node.next .dot {
        border-style: solid; border-color: transparent; background: var(--node-color);
        box-shadow: 0 0 12px color-mix(in srgb, var(--node-color) 65%, transparent);
      }
      .node.meilenstein .dot {
        border-style: solid; border-color: transparent; background: var(--node-color);
        box-shadow: 0 0 0 3px color-mix(in srgb, var(--node-color) 25%, transparent);
      }
      .node .kg { font-size: 0.7rem; font-weight: 700; white-space: nowrap; }
      .node .lbl { font-size: 0.64rem; color: var(--secondary-text-color); white-space: nowrap; }
      .node.next .lbl { color: var(--primary-text-color); font-weight: 700; }
      .link {
        flex: 0 0 18px; height: 2px; background: var(--divider-color); margin: 0 -4px;
        align-self: flex-start; margin-top: 17px;
      }
      .link.done { background: color-mix(in srgb, var(--node-color, var(--primary-color)) 45%, transparent); }

      /* ② Funfacts */
      .ff-row { display: flex; gap: 6px; flex-wrap: wrap; }
      .ff {
        display: inline-flex; align-items: center; gap: 5px;
        padding: 4px 10px; border-radius: 999px; font-size: 0.74rem; font-weight: 600;
        border: 1px solid color-mix(in srgb, var(--ff-color, var(--primary-color)) 45%, transparent);
        background: color-mix(in srgb, var(--ff-color, var(--primary-color)) 10%, transparent);
        color: var(--primary-text-color);
      }

      /* ③ Familien-Vergleich */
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
      .honest-note { font-size: 0.8rem; color: var(--secondary-text-color); font-style: italic; }
    </style>
  `;

  // ---------------------------------------------------------------------
  // Teil-Renderer
  // ---------------------------------------------------------------------
  const pathHtml = (bundle) => {
    const nodes = buildPath(bundle);
    if (!nodes.length) return "";
    const current = bundle?.e1rmKg ?? null;
    const color = bundle?.level != null ? LEVEL_COLORS[bundle.level] : "#9e9e9e";
    const parts = [];
    nodes.forEach((node, idx) => {
      let cls = "future";
      if (node.kind === "start") cls = "done";
      else if (current != null && node.kg <= current) cls = "done";
      if (node.kind === "meilenstein") cls = "meilenstein";
      const isNext =
        current != null &&
        node.kind === "zwischen" &&
        node.kg > current &&
        nodes.slice(0, idx).every((n) => n.kind === "start" || (current != null && n.kg <= current));
      const nodeColor = node.kind === "meilenstein" && bundle?.nextLevel != null
        ? (LEVEL_COLORS[bundle.nextLevel] || color)
        : color;
      const dotLabel =
        node.kind === "start" ? "🏁" : node.kind === "meilenstein" ? "🏆" : cls === "done" ? "✓" : "";
      const kgLabel = node.kind === "start" ? `${fmt(node.kg)} kg` : `${fmt(node.kg)} kg`;
      const lblLabel =
        node.kind === "start"
          ? "heute"
          : node.kind === "meilenstein"
            ? `Level ${node.level ?? "?"}`
            : isNext
              ? "nächstes Ziel"
              : "";
      parts.push(`
        <div class="node ${cls} ${isNext ? "next" : ""}" style="--node-color:${nodeColor}" title="${esc(kgLabel)}">
          <div class="dot">${dotLabel}</div>
          <div class="kg">${kgLabel}</div>
          <div class="lbl">${esc(lblLabel)}</div>
        </div>`);
      if (idx < nodes.length - 1) {
        parts.push(`<div class="link ${cls === "done" ? "done" : ""}" style="--node-color:${nodeColor}"></div>`);
      }
    });
    return `<div class="path">${parts.join("")}</div>`;
  };

  const funfactsHtml = (users, userId, bundle) => {
    const facts = buildFunfacts(users, userId, bundle);
    if (!facts.length) return "";
    const color = bundle?.level != null ? LEVEL_COLORS[bundle.level] : "var(--primary-color)";
    return `<div class="ff-row">${facts
      .map((f) => `<span class="ff" style="--ff-color:${color}">🎉 ${esc(f)}</span>`)
      .join("")}</div>`;
  };

  const honestNoteHtml = (bundle, user) => {
    if (!bundle) return "";
    if (bundle.level != null) return "";
    if (!user.profileSet) {
      return `<div class="honest-note">⚠️ Noch kein Profil für diese Person (m/w + Geburtsjahr). Ohne Profil wird NICHT klassifiziert — wir raten nicht. Profil setzen: Service <code>ha_fitness.set_user_profile</code>.</div>`;
    }
    return `<div class="honest-note">Profil ✓ — aber noch keine Trainingsdaten (e1RM) für diese Übung. Sobald Sätze existieren, erscheint die Progressions-Leiter.</div>`;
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
      return 8;
    }

    static getStubConfig() {
      return { type: "custom:hagym-strength-levels-card" };
    }

    connectedCallback() {
      if (!this.shadowRoot) this.attachShadow({ mode: "open" });
      // Event-Delegation am Shadow-Root: keine inline-onclick-Handler (Shadow-Falle).
      this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
      this._render();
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

    // Personal-Scope folgt dem Fokus-User (wie Motivation-Card).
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
      let visible = allow
        ? new Map(Array.from(users).filter(([id]) => allow.has(id)))
        : users;
      const ownId = this._hass?.user?.id ? String(this._hass.user.id) : null;
      if (ownId && visible.has(ownId)) visible = new Map([[ownId, visible.get(ownId)]]);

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
            return [p, b.level, b.percentile, b.e1rmKg, b.nextGoalWeightKg];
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
              const level = bundle?.level ?? null;
              const pill =
                level != null
                  ? `<span class="level-pill" style="--pill-color:${LEVEL_COLORS[level]}">Level ${level} · ${esc(bundle.levelLabel)}</span>`
                  : `<span class="level-pill" style="--pill-color:#9e9e9e">nicht eingestuft</span>`;
              const stats =
                bundle && level != null
                  ? `<span class="pb-stats">e1RM ${fmt(bundle.e1rmKg)} kg · ${fmt(bundle.ratio)}× KG · ${bundle.percentile != null ? `${fmt(bundle.percentile)} Perz.` : ""}</span>`
                  : "";
              const interpFlag = bundle?.interpolated
                ? `<span class="flag" title="Normwerte für diese Zelle wurden per stückweise-linearer Interpolation aus P10/P50/P90-Ankern genähert (dokumentiert in standards.py)">ℹ️ interpoliert</span>`
                : "";
              return `
                <div class="pattern-block">
                  <div class="pb-head">
                    <span class="pb-title">${esc(bundle?.exerciseName || PATTERN_SHORT[pattern] || pattern)}</span>
                    ${pill} ${stats} ${interpFlag}
                  </div>
                  ${pathHtml(bundle)}
                  ${funfactsHtml(users, focusId, bundle)}
                  ${honestNoteHtml(bundle, focusUser)}
                </div>`;
            })
            .join("")
        : `<div class="empty">Kein Fokus-User.</div>`;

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
            <div class="subtitle">Dein Weg in kurzen Schritten — die JSAMS-2024-Normen (n=809.986 Wettkampf-Lifts) bleiben der ehrliche Hintergrund, aber dein Ziel ist dein eigener Fortschritt.</div>
          </div>
          <div class="chips">${chips}</div>
          ${patternBlocks}
          <div class="sec-title">👨‍👩‍ Familien-Vergleich</div>
          <div class="fam-rows">${famRows}</div>
          <div class="foot">
            ${caveat ? `<div class="caveat">⚠️ ${esc(caveat)}</div>` : ""}
            <details>
              <summary>Wie funktionieren die Ziele?</summary>
              <p>Die Progressions-Leiter zeigt: 🏁 heute → 4 kurze Zwischenziele (geometrische
              Stufen zwischen deinem heutigen e1RM und der nächsten Level-Grenze, auf 0,5 kg gerundet)
              → 🏆 Meilenstein. e1RM nach Epley aus deinen besten Sätzen; Level-Bänder
              (&lt;20/20–40/40–70/70–90/≥90 Perzentil) kommen aus dem JSAMS-2024-Normgitter
              (passend zu Geschlecht + Altersband). Funfacts sind persönlich berechnet
              (KG-Multiple, Familien-Rang) — nie erfunden. Ohne Profil bleibt alles ehrlich
              <em>unknown</em>.</p>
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
      description: "Progressions-Leiter in kurzen Zwischenzielen + Meilenstein-Funfacts + Familien-Vergleich.",
      preview: true,
    });
  }

  // Utils früh laden, damit der erste Render nicht hängen bleibt.
  loadHAGymCardUtils().catch(() => {
    // eslint-disable-next-line no-console
    console.warn("HAGymCardUtils missing. Could not load /hagym_static/hagym-card-utils.js.");
  });
})();