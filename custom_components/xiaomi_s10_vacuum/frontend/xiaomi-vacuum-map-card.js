/*
 * Xiaomi Robot Vacuum S10+ management card (iOS style)
 * Bundled with the xiaomi_s10_vacuum integration and loaded automatically.
 *
 *   type: custom:xiaomi-vacuum-map-card
 *   entity: vacuum.xiaomi_robot_vacuum_s10        # required
 *   map_entity: image.xiaomi_robot_vacuum_s10_map  # optional, found automatically
 *   title: Vacuum                                  # optional
 *   appearance: auto                               # auto | light | dark
 *
 * The integration also adds a "Vacuum" page to the sidebar (xiaomi-vacuum-panel)
 * that shows this card for every S10+ without editing a dashboard.
 */
const DOMAIN = "xiaomi_s10_vacuum";
const VERSION = "0.4.0";

const STATE_LABELS = {
  cleaning: "Cleaning", docked: "Docked", idle: "Idle", paused: "Paused",
  returning: "Returning to dock", error: "Needs attention", unavailable: "Unavailable",
};

// Rounded, SF Symbols-like glyphs (24×24)
const ICONS = {
  play: '<path d="M8 5.6v12.8c0 .9 1 1.4 1.7.9l9.6-6.4c.7-.4.7-1.4 0-1.8L9.7 4.7C9 4.2 8 4.7 8 5.6z"/>',
  pause: '<rect x="6.5" y="5" width="3.8" height="14" rx="1.3"/><rect x="13.7" y="5" width="3.8" height="14" rx="1.3"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2.6"/>',
  home: '<path d="M12.7 3.3a1 1 0 0 0-1.4 0L3.6 10.6c-.6.6-.2 1.6.7 1.6H5.5V19c0 .9.7 1.5 1.5 1.5h3V15.8c0-.5.4-.9.9-.9h2.2c.5 0 .9.4.9.9v4.7h3c.8 0 1.5-.6 1.5-1.5v-6.8h1.2c.9 0 1.3-1 .7-1.6z"/>',
  locate: '<path d="M20.3 3.7c.5.5.6 1.1.3 1.8l-6.5 14.6c-.5 1.1-2.1 1-2.4-.2l-1.5-5.6-5.6-1.5c-1.2-.3-1.3-1.9-.2-2.4l14.6-6.5c.6-.3 1.3-.2 1.3-.2z"/>',
  refresh: '<path d="M12 4.5a7.5 7.5 0 0 1 6.9 4.6l.6-1.4a1 1 0 1 1 1.8.8l-1.7 3.7a1 1 0 0 1-1.3.5L14.6 11a1 1 0 0 1 .8-1.8l1.6.7A5.5 5.5 0 1 0 17.4 14a1 1 0 0 1 1.9.6A7.5 7.5 0 1 1 12 4.5z"/>',
  check: '<path d="M9.6 17.3c-.3 0-.6-.1-.8-.4l-3.6-4.1a1 1 0 0 1 1.5-1.3l2.8 3.2 7.2-8.4a1 1 0 0 1 1.5 1.3l-7.9 9.3c-.2.3-.4.4-.7.4z"/>',
  chevrons: '<path d="M12 4.5c.3 0 .5.1.7.3l3.4 3.4a1 1 0 0 1-1.4 1.4L12 6.9 9.3 9.6a1 1 0 0 1-1.4-1.4l3.4-3.4c.2-.2.4-.3.7-.3zm0 15c-.3 0-.5-.1-.7-.3l-3.4-3.4a1 1 0 0 1 1.4-1.4l2.7 2.7 2.7-2.7a1 1 0 0 1 1.4 1.4l-3.4 3.4c-.2.2-.4.3-.7.3z"/>',
  bolt: '<path d="M13.2 2.8 5.6 13c-.4.5 0 1.2.6 1.2h4.6l-1.2 6.4c-.1.6.6.9 1 .4l7.6-10.2c.4-.5 0-1.2-.6-1.2H13l1.2-6.4c.1-.6-.6-.9-1-.4z"/>',
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));
const icon = (name, cls = "") => `<svg class="ic ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;

class XiaomiVacuumMapCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._mode = "all";          // all | rooms | zone
    this._selected = new Set();  // room ids
    this._zones = [];            // [x0, y0, x1, y1] in image px
    this._repeats = 1;
    this._drag = null;
    this._sig = "";
  }

  static getStubConfig(hass) {
    const vac = Object.values(hass.entities || {}).find(
      (e) => e.platform === DOMAIN && e.entity_id.startsWith("vacuum."));
    return { entity: vac ? vac.entity_id : "vacuum.xiaomi_robot_vacuum_s10" };
  }

  setConfig(config) {
    if (!config || !config.entity) throw new Error("Set 'entity' to your vacuum entity");
    this._config = { appearance: "auto", ...config };
    this._sig = "";
    if (this._hass) this._render();
  }

  getCardSize() { return 10; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    const ids = this._related();
    const sig = Object.values(ids).flat().map((id) => {
      const s = hass.states[id];
      return s ? `${id}:${s.last_updated}:${s.state}` : id;
    }).join("|") + `|dark:${this._isDark()}`;
    if (sig === this._sig || this._drag) return;
    this._sig = sig;
    this._render();
  }

  _isDark() {
    const a = this._config.appearance;
    if (a === "dark") return true;
    if (a === "light") return false;
    return Boolean(this._hass && this._hass.themes && this._hass.themes.darkMode);
  }

  // ---- entity discovery ---------------------------------------------------
  _related() {
    const hass = this._hass;
    const vac = this._config.entity;
    const reg = hass.entities || {};
    const device = reg[vac] && reg[vac].device_id;
    const siblings = Object.values(reg).filter((e) => device && e.device_id === device);
    const find = (domain, key) => {
      const hit = siblings.find((e) => e.entity_id.startsWith(domain + ".") &&
        (e.translation_key === key || e.entity_id.endsWith("_" + key)));
      return hit ? hit.entity_id : undefined;
    };
    const map = this._config.map_entity || find("image", "map");
    return {
      vacuum: [vac],
      map: map ? [map] : [],
      water: [find("select", "water_volume")].filter(Boolean),
      mode: [find("select", "cleaning_mode")].filter(Boolean),
      consumables: ["main_brush_left", "side_brush_left", "filter_left"]
        .map((k) => find("sensor", k)).filter(Boolean),
      area: [find("sensor", "cleaned_area")].filter(Boolean),
      time: [find("sensor", "cleaning_time")].filter(Boolean),
    };
  }

  // ---- rendering ----------------------------------------------------------
  _segmented(options, current, kind, labelFn = (o) => this._pretty(o)) {
    return `<div class="seg" role="radiogroup" style="--n:${options.length}">${options.map((o) =>
      `<button role="radio" aria-checked="${o === current}" class="${o === current ? "on" : ""}" data-${kind}="${esc(o)}">${esc(labelFn(o))}</button>`).join("")}</div>`;
  }

  _battery(level, charging) {
    const v = Math.max(0, Math.min(100, Number(level) || 0));
    const color = charging ? "var(--green)" : v <= 20 ? "var(--red)" : "var(--label)";
    return `<span class="battery" aria-label="Battery ${v}%">
      <span class="pct">${v}%</span>
      <svg viewBox="0 0 27 13" class="batt" aria-hidden="true">
        <rect x=".5" y=".5" width="23" height="12" rx="3.6" fill="none" stroke="currentColor" stroke-opacity=".38"/>
        <rect x="2" y="2" width="${(20 * v) / 100}" height="9" rx="2.2" fill="${color}"/>
        <path d="M25 4.5v4c.8-.3 1.3-1.1 1.3-2s-.5-1.7-1.3-2z" fill="currentColor" fill-opacity=".4"/>
      </svg>${charging ? icon("bolt", "bolt") : ""}</span>`;
  }

  _render() {
    const hass = this._hass;
    const ids = this._related();
    const vac = hass.states[ids.vacuum[0]];
    const dark = this._isDark();
    if (!vac) {
      this.shadowRoot.innerHTML = `${this._style()}<ha-card class="ios ${dark ? "dark" : ""}"><div class="empty">Entity not found: ${esc(this._config.entity)}</div></ha-card>`;
      return;
    }
    const mapState = ids.map[0] && hass.states[ids.map[0]];
    const attrs = (mapState && mapState.attributes) || {};
    const rooms = attrs.rooms || [];
    const W = attrs.image_width || 0;
    const H = attrs.image_height || 0;
    const imgUrl = mapState && attrs.entity_picture
      ? hass.hassUrl(`${attrs.entity_picture}&t=${encodeURIComponent(mapState.state)}`) : null;
    const name = this._config.title || vac.attributes.friendly_name || "Vacuum";
    const st = vac.state;
    const cleaning = st === "cleaning";
    const area = ids.area[0] && hass.states[ids.area[0]];
    const time = ids.time[0] && hass.states[ids.time[0]];
    const sub = [STATE_LABELS[st] || this._pretty(st)];
    if (area && !["unknown", "unavailable"].includes(area.state)) sub.push(`${area.state} m²`);
    if (time && !["unknown", "unavailable"].includes(time.state)) sub.push(`${time.state} min`);

    // Map overlay
    const roomSvg = rooms.map((r) => {
      const sel = this._selected.has(r.id);
      const rects = (r.rects || []).map(([x, y, w, h]) =>
        `<rect x="${x}" y="${y}" width="${w}" height="${h}"/>`).join("");
      return `<g class="room ${sel ? "sel" : ""}" data-room="${r.id}">${rects}</g>`;
    }).join("");
    const fs = Math.max(13, Math.round(W / 42));
    const labelSvg = rooms.filter((r) => r.center).map((r) => {
      const sel = this._selected.has(r.id);
      const label = esc(r.name);
      const w = Math.round(label.length * fs * 0.56 + fs * 1.4 + (sel ? fs : 0));
      return `<g class="label ${sel ? "sel" : ""}" data-room="${r.id}" transform="translate(${r.center[0]},${r.center[1]})">
        <rect x="${-w / 2}" y="${-fs * 0.85}" width="${w}" height="${fs * 1.7}" rx="${fs * 0.85}"/>
        <text x="${sel ? fs * 0.45 : 0}" y="${fs * 0.36}" font-size="${fs}">${label}</text>
        ${sel ? `<svg x="${-w / 2 + fs * 0.45}" y="${-fs * 0.5}" width="${fs}" height="${fs}" viewBox="0 0 24 24" class="lcheck">${ICONS.check}</svg>` : ""}</g>`;
    }).join("");
    const zoneSvg = this._zones.map((z, i) =>
      `<rect class="zone" data-zone="${i}" rx="${fs * 0.4}" x="${Math.min(z[0], z[2])}" y="${Math.min(z[1], z[3])}"
        width="${Math.abs(z[2] - z[0])}" height="${Math.abs(z[3] - z[1])}"/>`).join("");

    let mapHtml;
    if (imgUrl && W && H) {
      mapHtml = `<div class="map mode-${this._mode}">
        <img src="${esc(imgUrl)}" width="${W}" height="${H}" alt="Vacuum map" draggable="false"/>
        <svg class="overlay ${this._mode === "rooms" && this._selected.size ? "has-sel" : ""}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">
          ${this._mode === "rooms" ? roomSvg + labelSvg : ""}
          ${this._mode === "zone" ? zoneSvg + `<rect class="zone drawing" id="drawing" rx="${fs * 0.4}" width="0" height="0"/>` : ""}
        </svg>
        <div class="glass-bar">
          <button class="glass" data-act="refresh" title="Refresh map" aria-label="Refresh map">${icon("refresh")}</button>
        </div>
        ${this._mode === "zone" ? `<div class="toast">${this._zones.length ? `${this._zones.length} of 4 zones · tap one to remove` : "Drag to draw a zone"}</div>` : ""}
      </div>`;
    } else {
      const err = attrs.map_error || vac.attributes.map_error;
      mapHtml = `<div class="map nomap"><div class="spinner"></div><div>${err ? esc(err) : "Loading map…"}</div>
        <button class="tinted small" data-act="refresh">Try again</button></div>`;
    }

    // Controls
    let primaryLabel = "Clean Everything";
    if (this._mode === "rooms") primaryLabel = this._selected.size ? `Clean ${this._selected.size} Room${this._selected.size > 1 ? "s" : ""}` : "Select Rooms";
    if (this._mode === "zone") primaryLabel = this._zones.length ? `Clean ${this._zones.length} Zone${this._zones.length > 1 ? "s" : ""}` : "Draw a Zone";
    const primaryDisabled = (this._mode === "rooms" && !this._selected.size) || (this._mode === "zone" && !this._zones.length);

    const fanList = vac.attributes.fan_speed_list || [];
    const fan = vac.attributes.fan_speed;
    const water = ids.water[0] && hass.states[ids.water[0]];
    const cmode = ids.mode[0] && hass.states[ids.mode[0]];

    const settings = [];
    if (fanList.length) settings.push(`<div class="cell stack"><span class="cl">Suction</span>${this._segmented(fanList, fan, "fan")}</div>`);
    if (water) settings.push(`<div class="cell stack"><span class="cl">Water Flow</span>${this._segmented(water.attributes.options || [], water.state, "water")}</div>`);
    if (cmode) {
      settings.push(`<div class="cell"><span class="cl">Mode</span>
        <label class="popup"><span>${esc(this._pretty(cmode.state))}</span>${icon("chevrons")}
          <select data-cmode-select aria-label="Cleaning mode">${(cmode.attributes.options || []).map((o) =>
            `<option value="${esc(o)}" ${o === cmode.state ? "selected" : ""}>${esc(this._pretty(o))}</option>`).join("")}</select>
        </label></div>`);
    }
    if (this._mode !== "all") {
      settings.push(`<div class="cell"><span class="cl">Passes</span>
        <div class="seg compact" style="--n:3">${[1, 2, 3].map((n) =>
          `<button class="${this._repeats === n ? "on" : ""}" data-repeats="${n}">${n}×</button>`).join("")}</div></div>`);
    }

    const consumables = ids.consumables.map((id) => {
      const s = hass.states[id];
      if (!s) return "";
      const v = Number(s.state);
      const label = (s.attributes.friendly_name || id).replace(vac.attributes.friendly_name || "", "").replace(/ left$/i, "").trim();
      const pct = isNaN(v) ? 0 : Math.max(0, Math.min(100, v));
      const cls = v <= 10 ? "red" : v <= 25 ? "orange" : "";
      return `<div class="cell"><span class="cl">${esc(label)}</span>
        <div class="progress"><i class="${cls}" style="width:${pct}%"></i></div>
        <span class="value ${cls}">${isNaN(v) ? "–" : v + "%"}</span></div>`;
    }).join("");

    const ctrl = (act, ic, label) =>
      `<button class="ctrl" data-act="${act}" aria-label="${label}"><span class="disc">${icon(ic)}</span><span class="cap">${label}</span></button>`;

    this.shadowRoot.innerHTML = `${this._style()}
      <ha-card class="ios ${dark ? "dark" : ""}">
        <div class="header">
          <div class="htext">
            <div class="title">${esc(name)}</div>
            <div class="subtitle"><span class="dot s-${esc(st)}"></span>${esc(sub.join(" · "))}</div>
          </div>
          ${vac.attributes.battery_level != null ? this._battery(vac.attributes.battery_level, st === "docked") : ""}
        </div>

        ${mapHtml}

        <div class="seg big" role="tablist" style="--n:3">
          ${["all", "rooms", "zone"].map((m) => `<button role="tab" aria-selected="${this._mode === m}" class="${this._mode === m ? "on" : ""}" data-mode="${m}">${{ all: "Full", rooms: "Rooms", zone: "Zone" }[m]}</button>`).join("")}
        </div>

        ${this._mode === "rooms" && rooms.length ? `<div class="capsules">${rooms.map((r) => {
          const on = this._selected.has(r.id);
          return `<button class="capsule ${on ? "on" : ""}" aria-pressed="${on}" data-room="${r.id}">${on ? icon("check") : ""}${esc(r.name)}</button>`;
        }).join("")}</div>` : ""}

        <button class="primary" data-act="primary" ${primaryDisabled ? "disabled" : ""}>${icon("play")}<span>${esc(primaryLabel)}</span></button>

        <div class="controls">
          ${ctrl("pause", "pause", "Pause")}
          ${ctrl("stop", "stop", "Stop")}
          ${ctrl("dock", "home", "Dock")}
          ${ctrl("locate", "locate", "Find")}
        </div>

        ${settings.length ? `<div class="section">Cleaning</div><div class="group">${settings.join("")}</div>` : ""}
        ${consumables ? `<div class="section">Maintenance</div><div class="group">${consumables}</div>` : ""}
      </ha-card>`;
    this._bind(attrs, water, cmode);
  }

  _pretty(s) {
    return String(s ?? "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
  }

  // ---- events -------------------------------------------------------------
  _bind(attrs, water, cmode) {
    const root = this.shadowRoot;
    const ent = this._config.entity;
    root.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => {
      this._mode = b.dataset.mode; this._render();
    }));
    root.querySelectorAll("[data-room]").forEach((el) => el.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const id = Number(el.dataset.room);
      this._selected.has(id) ? this._selected.delete(id) : this._selected.add(id);
      this._render();
    }));
    root.querySelectorAll("[data-repeats]").forEach((b) => b.addEventListener("click", () => {
      this._repeats = Number(b.dataset.repeats); this._render();
    }));
    root.querySelectorAll("[data-fan]").forEach((b) => b.addEventListener("click", () =>
      this._call("vacuum", "set_fan_speed", { entity_id: ent, fan_speed: b.dataset.fan })));
    root.querySelectorAll("[data-water]").forEach((b) => b.addEventListener("click", () =>
      this._call("select", "select_option", { entity_id: water.entity_id, option: b.dataset.water })));
    const sel = root.querySelector("[data-cmode-select]");
    if (sel) sel.addEventListener("change", () =>
      this._call("select", "select_option", { entity_id: cmode.entity_id, option: sel.value }));
    root.querySelectorAll("[data-zone]").forEach((z) => z.addEventListener("click", (ev) => {
      ev.stopPropagation();
      this._zones.splice(Number(z.dataset.zone), 1); this._render();
    }));
    root.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => this._act(b.dataset.act, attrs)));

    const svg = root.querySelector("svg.overlay");
    if (svg && this._mode === "zone") this._bindZoneDrawing(svg);
  }

  _bindZoneDrawing(svg) {
    const drawing = svg.querySelector("#drawing");
    const pt = (ev) => {
      const p = svg.createSVGPoint();
      p.x = ev.clientX; p.y = ev.clientY;
      const r = p.matrixTransform(svg.getScreenCTM().inverse());
      return [r.x, r.y];
    };
    svg.addEventListener("pointerdown", (ev) => {
      if (ev.target.dataset && ev.target.dataset.zone) return;
      if (this._zones.length >= 4) return;
      svg.setPointerCapture(ev.pointerId);
      this._drag = { start: pt(ev), end: pt(ev) };
      ev.preventDefault();
    });
    svg.addEventListener("pointermove", (ev) => {
      if (!this._drag) return;
      this._drag.end = pt(ev);
      const [x0, y0] = this._drag.start, [x1, y1] = this._drag.end;
      drawing.setAttribute("x", Math.min(x0, x1)); drawing.setAttribute("y", Math.min(y0, y1));
      drawing.setAttribute("width", Math.abs(x1 - x0)); drawing.setAttribute("height", Math.abs(y1 - y0));
    });
    const finish = () => {
      if (!this._drag) return;
      const [x0, y0] = this._drag.start, [x1, y1] = this._drag.end;
      this._drag = null;
      if (Math.abs(x1 - x0) > 8 && Math.abs(y1 - y0) > 8) this._zones.push([x0, y0, x1, y1]);
      this._sig = "";
      this._render();
    };
    svg.addEventListener("pointerup", finish);
    svg.addEventListener("pointercancel", finish);
  }

  _pxToMm(cal, px, py) {
    const col = px / cal.scale + cal.crop_x;
    const row = cal.height - (py / cal.scale + cal.crop_y);
    return [Math.round(col * cal.grid + cal.left), Math.round(row * cal.grid + cal.top)];
  }

  _act(act, attrs) {
    const ent = this._config.entity;
    const base = { entity_id: ent };
    switch (act) {
      case "primary":
        if (this._mode === "all") return this._call("vacuum", "start", base);
        if (this._mode === "rooms") {
          return this._call(DOMAIN, "clean_rooms", { ...base, rooms: [...this._selected], repeats: this._repeats });
        }
        if (this._mode === "zone" && attrs.calibration) {
          const zones = this._zones.map(([x0, y0, x1, y1]) => {
            const a = this._pxToMm(attrs.calibration, x0, y0);
            const b = this._pxToMm(attrs.calibration, x1, y1);
            return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
          });
          return this._call(DOMAIN, "clean_zone", { ...base, zones, repeats: this._repeats });
        }
        return;
      case "pause": return this._call("vacuum", "pause", base);
      case "stop": return this._call("vacuum", "stop", base);
      case "dock": return this._call("vacuum", "return_to_base", base);
      case "locate": return this._call("vacuum", "locate", base);
      case "refresh": return this._call(DOMAIN, "refresh_map", base);
    }
  }

  async _call(domain, service, data) {
    try {
      await this._hass.callService(domain, service, data);
    } catch (err) {
      this.dispatchEvent(new CustomEvent("hass-notification", {
        detail: { message: `${domain}.${service} failed: ${err.message || err}` },
        bubbles: true, composed: true,
      }));
    }
  }

  _style() {
    return `<style>
      /* iOS system palette — light */
      .ios {
        --blue: #007AFF; --green: #34C759; --red: #FF3B30; --orange: #FF9500;
        --label: #000; --label2: rgba(60,60,67,.6); --label3: rgba(60,60,67,.3);
        --sep: rgba(60,60,67,.18); --fill: rgba(118,118,128,.12); --fill2: rgba(120,120,128,.16);
        --bg: #FFFFFF; --group: #F2F2F7; --thumb: #FFFFFF; --map: #F2F2F7;
        --glass: rgba(255,255,255,.72); --glass-border: rgba(0,0,0,.06);
        --shadow: 0 3px 8px rgba(0,0,0,.12), 0 3px 1px rgba(0,0,0,.04);
      }
      /* iOS system palette — dark */
      .ios.dark {
        --blue: #0A84FF; --green: #30D158; --red: #FF453A; --orange: #FF9F0A;
        --label: #FFF; --label2: rgba(235,235,245,.6); --label3: rgba(235,235,245,.3);
        --sep: rgba(84,84,88,.6); --fill: rgba(118,118,128,.24); --fill2: rgba(120,120,128,.32);
        --bg: #1C1C1E; --group: #2C2C2E; --thumb: #636366; --map: #2C2C2E;
        --glass: rgba(44,44,46,.72); --glass-border: rgba(255,255,255,.08);
        --shadow: 0 3px 8px rgba(0,0,0,.4);
      }
      ha-card.ios {
        background: var(--bg); color: var(--label);
        border: none; border-radius: 22px; padding: 16px;
        display: flex; flex-direction: column; gap: 14px; overflow: hidden;
        font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro Display", system-ui, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
        -webkit-font-smoothing: antialiased; letter-spacing: -0.01em;
        -webkit-tap-highlight-color: transparent;
      }
      button { font: inherit; color: inherit; -webkit-tap-highlight-color: transparent; }
      .ic { width: 20px; height: 20px; fill: currentColor; flex: none; }
      .empty { color: var(--red); font-size: 15px; }

      /* Header */
      .header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 2px 2px 0; }
      .htext { min-width: 0; }
      .title { font-size: 22px; font-weight: 700; letter-spacing: -0.02em; line-height: 1.15; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .subtitle { margin-top: 3px; font-size: 15px; color: var(--label2); display: flex; align-items: center; gap: 6px; }
      .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--label3); flex: none; }
      .dot.s-cleaning { background: var(--blue); box-shadow: 0 0 0 3px color-mix(in srgb, var(--blue) 25%, transparent); }
      .dot.s-docked { background: var(--green); }
      .dot.s-returning, .dot.s-paused { background: var(--orange); }
      .dot.s-error { background: var(--red); }
      .battery { display: inline-flex; align-items: center; gap: 5px; font-size: 15px; font-weight: 600; font-variant-numeric: tabular-nums; padding-top: 4px; }
      .batt { width: 27px; height: 13px; color: var(--label); }
      .bolt { width: 14px; height: 14px; margin-left: -3px; fill: var(--green); }

      /* Map */
      .map { position: relative; width: 100%; border-radius: 16px; overflow: hidden; background: var(--map); touch-action: none; }
      .map img { display: block; width: 100%; height: auto; user-select: none; -webkit-user-drag: none; }
      .overlay { position: absolute; inset: 0; width: 100%; height: 100%; }
      .map.mode-zone .overlay { cursor: crosshair; }
      .room rect { fill: transparent; cursor: pointer; }
      .room rect { transition: fill-opacity .2s; }
      .has-sel .room:not(.sel) rect { fill: var(--map); fill-opacity: .72; }
      .label { cursor: pointer; }
      .label rect { fill: var(--glass); stroke: var(--glass-border); stroke-width: 1; }
      .label text { fill: var(--label); text-anchor: middle; font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif; font-weight: 600; pointer-events: none; }
      .label.sel rect { fill: var(--blue); stroke: none; }
      .label.sel text { fill: #fff; }
      .lcheck { fill: #fff; pointer-events: none; }
      .zone { fill: var(--blue); fill-opacity: .18; stroke: var(--blue); stroke-width: 3; cursor: pointer; }
      .zone.drawing { pointer-events: none; stroke-dasharray: 10 6; }
      .glass-bar { position: absolute; top: 10px; right: 10px; display: flex; flex-direction: column; border-radius: 12px; overflow: hidden;
        background: var(--glass); -webkit-backdrop-filter: saturate(180%) blur(20px); backdrop-filter: saturate(180%) blur(20px);
        box-shadow: var(--shadow); border: .5px solid var(--glass-border); }
      .glass { width: 40px; height: 40px; border: 0; background: none; color: var(--blue); display: grid; place-items: center; cursor: pointer; }
      .glass:active { background: var(--fill); }
      .toast { position: absolute; left: 50%; bottom: 12px; transform: translateX(-50%); padding: 7px 14px; border-radius: 18px; font-size: 13px; font-weight: 500;
        background: var(--glass); -webkit-backdrop-filter: blur(20px); backdrop-filter: blur(20px); box-shadow: var(--shadow); white-space: nowrap; pointer-events: none; }
      .nomap { display: flex; flex-direction: column; align-items: center; gap: 12px; padding: 56px 20px; color: var(--label2); font-size: 15px; text-align: center; }
      .spinner { width: 22px; height: 22px; border-radius: 50%; border: 2.5px solid var(--fill2); border-top-color: var(--label2); animation: spin .9s linear infinite; }
      @keyframes spin { to { transform: rotate(360deg); } }

      /* Segmented control */
      .seg { display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); gap: 2px; padding: 2px; border-radius: 9px; background: var(--fill); }
      .seg button { border: 0; background: none; border-radius: 7px; padding: 6px 4px; font-size: 13px; font-weight: 500; cursor: pointer;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; transition: background .2s, box-shadow .2s; min-height: 28px; }
      .seg button.on { background: var(--thumb); font-weight: 600; box-shadow: 0 3px 8px rgba(0,0,0,.12), 0 3px 1px rgba(0,0,0,.04); }
      .seg.big button { font-size: 14px; min-height: 32px; }
      .seg.compact { width: 150px; flex: none; }

      /* Capsules */
      .capsules { display: flex; flex-wrap: wrap; gap: 8px; }
      .capsule { display: inline-flex; align-items: center; gap: 4px; border: 0; border-radius: 999px; padding: 7px 14px; min-height: 34px;
        background: var(--fill); color: var(--label); font-size: 15px; cursor: pointer; transition: transform .1s; }
      .capsule .ic { width: 16px; height: 16px; margin-left: -4px; }
      .capsule.on { background: var(--blue); color: #fff; font-weight: 600; }
      .capsule:active { transform: scale(.96); }

      /* Primary + controls */
      .primary { display: flex; align-items: center; justify-content: center; gap: 8px; width: 100%; min-height: 50px; border: 0; border-radius: 14px;
        background: var(--blue); color: #fff; font-size: 17px; font-weight: 600; cursor: pointer; transition: transform .1s, opacity .2s; }
      .primary .ic { width: 18px; height: 18px; }
      .primary:active:not([disabled]) { transform: scale(.98); opacity: .85; }
      .primary[disabled] { background: var(--fill); color: var(--label3); cursor: default; }
      .controls { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
      .ctrl { display: flex; flex-direction: column; align-items: center; gap: 6px; border: 0; background: none; cursor: pointer; padding: 0; }
      .disc { width: 52px; height: 52px; border-radius: 50%; background: var(--fill); color: var(--blue); display: grid; place-items: center; transition: transform .1s, background .2s; }
      .disc .ic { width: 22px; height: 22px; }
      .ctrl:active .disc { transform: scale(.92); background: var(--fill2); }
      .cap { font-size: 12px; color: var(--label2); }

      /* Grouped list */
      .section { margin: 6px 0 -8px 16px; font-size: 13px; color: var(--label2); text-transform: uppercase; letter-spacing: .02em; }
      .group { background: var(--group); border-radius: 12px; overflow: hidden; }
      .cell { display: flex; align-items: center; gap: 12px; min-height: 44px; padding: 8px 16px; position: relative; box-sizing: border-box; }
      .cell + .cell::before { content: ""; position: absolute; top: 0; left: 16px; right: 0; height: .5px; background: var(--sep); }
      .cell.stack { flex-direction: column; align-items: stretch; gap: 8px; padding: 11px 16px 12px; }
      .cl { font-size: 17px; flex: 1 1 auto; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .cell.stack .cl { flex: none; }
      .popup { position: relative; display: inline-flex; align-items: center; gap: 2px; color: var(--label2); font-size: 17px; cursor: pointer; }
      .popup .ic { width: 16px; height: 16px; }
      .popup select { position: absolute; inset: 0; opacity: 0; cursor: pointer; font-size: 17px; }
      .progress { flex: 0 1 45%; height: 6px; border-radius: 3px; background: var(--fill2); overflow: hidden; }
      .progress i { display: block; height: 100%; border-radius: 3px; background: var(--green); }
      .progress i.orange { background: var(--orange); }
      .progress i.red { background: var(--red); }
      .value { width: 44px; text-align: right; font-size: 17px; color: var(--label2); font-variant-numeric: tabular-nums; }
      .value.red { color: var(--red); }
      .tinted { border: 0; border-radius: 999px; padding: 7px 16px; background: color-mix(in srgb, var(--blue) 15%, transparent); color: var(--blue); font-weight: 600; font-size: 15px; cursor: pointer; }

      @media (max-width: 400px) {
        ha-card.ios { padding: 14px; border-radius: 20px; }
        .disc { width: 48px; height: 48px; }
        .cl, .value, .popup { font-size: 16px; }
      }
      @media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }
    </style>`;
  }
}

// Full-page sidebar panel: one card per robot of this integration.
class XiaomiVacuumPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._cards = new Map();
    this._key = null;
  }

  set narrow(v) { this._narrow = v; if (this._hass) this._update(); }
  set panel(v) { this._panel = v; }
  set route(v) { this._route = v; }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  _vacuums() {
    const hass = this._hass;
    return Object.values(hass.entities || {})
      .filter((e) => e.platform === DOMAIN && e.entity_id.startsWith("vacuum.") && !e.hidden)
      .map((e) => e.entity_id)
      .sort();
  }

  _update() {
    const hass = this._hass;
    const dark = Boolean(hass.themes && hass.themes.darkMode);
    const vacs = this._vacuums();
    const key = `${vacs.join(",")}|${dark}|${Boolean(this._narrow)}`;
    if (key !== this._key) {
      this._key = key;
      this._build(vacs, dark);
    }
    if (this._menu) { this._menu.hass = hass; this._menu.narrow = this._narrow; }
    for (const card of this._cards.values()) card.hass = hass;
  }

  _build(vacs, dark) {
    const root = this.shadowRoot;
    root.innerHTML = `<style>
      :host { display: block; min-height: 100vh;
        background: ${dark ? "#000000" : "#F2F2F7"};
        color: ${dark ? "#FFFFFF" : "#000000"};
        font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
      header { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 4px;
        height: 56px; padding: 0 12px; padding-top: env(safe-area-inset-top);
        background: ${dark ? "rgba(0,0,0,.72)" : "rgba(242,242,247,.8)"};
        -webkit-backdrop-filter: saturate(180%) blur(20px); backdrop-filter: saturate(180%) blur(20px);
        border-bottom: .5px solid ${dark ? "rgba(84,84,88,.6)" : "rgba(60,60,67,.29)"}; }
      h1 { margin: 0; font-size: 17px; font-weight: 600; letter-spacing: -.4px; }
      .menu { width: 40px; height: 40px; display: grid; place-items: center; border: 0; background: none;
        color: inherit; border-radius: 10px; cursor: pointer; }
      .menu svg { width: 22px; height: 22px; fill: currentColor; }
      main { max-width: 640px; margin: 0 auto; padding: 16px 12px 40px; display: grid; gap: 16px; }
      .note { background: ${dark ? "#1C1C1E" : "#FFFFFF"}; border-radius: 16px; padding: 20px; line-height: 1.4;
        font-size: 15px; color: ${dark ? "rgba(235,235,245,.6)" : "rgba(60,60,67,.6)"}; }
      .note b { color: ${dark ? "#FFFFFF" : "#000000"}; font-size: 17px; display: block; margin-bottom: 6px; }
    </style>
    <header><span class="slot"></span><h1>Vacuum</h1></header>
    <main></main>`;

    const slot = root.querySelector(".slot");
    this._menu = null;
    if (this._narrow) {
      if (customElements.get("ha-menu-button")) {
        this._menu = document.createElement("ha-menu-button");
        slot.appendChild(this._menu);
      } else {
        const b = document.createElement("button");
        b.className = "menu";
        b.setAttribute("aria-label", "Menu");
        b.innerHTML = '<svg viewBox="0 0 24 24"><path d="M3 6h18v2H3zm0 5h18v2H3zm0 5h18v2H3z"/></svg>';
        b.addEventListener("click", () => this.dispatchEvent(
          new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true })));
        slot.appendChild(b);
      }
    }

    const main = root.querySelector("main");
    const old = this._cards;
    this._cards = new Map();
    if (!vacs.length) {
      main.innerHTML = `<div class="note"><b>No robot yet</b>
        The Xiaomi S10+ integration hasn't created a vacuum entity. Open
        Settings → Devices &amp; services → Xiaomi Robot Vacuum S10+ and check that it is set up.</div>`;
      return;
    }
    for (const id of vacs) {
      let card = old.get(id);
      if (!card) {
        card = document.createElement("xiaomi-vacuum-map-card");
        card.setConfig({ entity: id });
      }
      this._cards.set(id, card);
      main.appendChild(card);
    }
  }
}

if (!customElements.get("xiaomi-vacuum-panel")) {
  customElements.define("xiaomi-vacuum-panel", XiaomiVacuumPanel);
}

if (!customElements.get("xiaomi-vacuum-map-card")) {
  customElements.define("xiaomi-vacuum-map-card", XiaomiVacuumMapCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "xiaomi-vacuum-map-card",
    name: "Xiaomi S10+ vacuum map",
    description: "iOS-style map, room and zone cleaning, and controls for the Xiaomi Robot Vacuum S10+",
    preview: false,
  });
  console.info(`%c XIAOMI-VACUUM-MAP-CARD %c ${VERSION} `, "background:#007AFF;color:#fff;border-radius:4px", "");
}
