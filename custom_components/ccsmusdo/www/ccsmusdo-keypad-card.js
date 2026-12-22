const KEYPAD_THEMES = {
  dark: {
    label: "Zwart / Staal (standaard)",
    background: `linear-gradient(135deg,
      rgba(215,215,215,0.92) 0%,
      rgba(95,95,95,0.95) 26%,
      rgba(35,35,35,0.98) 48%,
      #050505 48.2%,
      #000000 100%)`,
    borderColor: "#000000",
    brandSecondary: "#b0b0b0",
    keyLight: "#d8eeff",
    keyDark: "#d8eeff",
    keyShadow: "rgba(0, 0, 0, 0.45)",
  },
};

function _normalizeHex(value) {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  const shortMatch = /^#?([0-9a-fA-F]{3})$/.exec(trimmed);
  if (shortMatch) {
    const expanded = shortMatch[1]
      .split("")
      .map((ch) => ch + ch)
      .join("");
    return `#${expanded.toLowerCase()}`;
  }
  const match = /^#?([0-9a-fA-F]{6})$/.exec(trimmed);
  return match ? `#${match[1].toLowerCase()}` : null;
}

function _shadeHex(hex, percent) {
  const norm = _normalizeHex(hex) || "#2f343b";
  const num = parseInt(norm.slice(1), 16);
  const r = (num >> 16) & 255;
  const g = (num >> 8) & 255;
  const b = num & 255;

  const adjust = (channel) => {
    const target = percent >= 0 ? 255 : 0;
    const factor = Math.min(1, Math.abs(percent) / 100);
    return Math.round(channel + (target - channel) * factor);
  };

  const toHex = (v) => v.toString(16).padStart(2, "0");
  return `#${toHex(adjust(r))}${toHex(adjust(g))}${toHex(adjust(b))}`;
}

function _relativeLuminance(hex) {
  const norm = _normalizeHex(hex) || "#2f343b";
  const num = parseInt(norm.slice(1), 16);
  const channels = [(num >> 16) & 255, (num >> 8) & 255, num & 255].map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function _clampByte(v) {
  return Math.max(0, Math.min(255, Math.round(v)));
}

function _rgbToHex(r, g, b) {
  const toHex = (v) => _clampByte(v).toString(16).padStart(2, "0");
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

function _hexToRgb(hex) {
  const norm = _normalizeHex(hex);
  if (!norm) return { r: 47, g: 52, b: 59 };
  const num = parseInt(norm.slice(1), 16);
  return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
}

function _rgbToHsv(r, g, b) {
  r /= 255;
  g /= 255;
  b /= 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const d = max - min;
  let h = 0;
  if (d !== 0) {
    if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
    else if (max === g) h = ((b - r) / d + 2) / 6;
    else h = ((r - g) / d + 4) / 6;
  }
  const s = max === 0 ? 0 : d / max;
  return { h: h * 360, s, v: max };
}

function _hsvToRgb(h, s, v) {
  h = ((h % 360) + 360) % 360;
  const c = v * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = v - c;
  let r1 = 0;
  let g1 = 0;
  let b1 = 0;
  if (h < 60) [r1, g1, b1] = [c, x, 0];
  else if (h < 120) [r1, g1, b1] = [x, c, 0];
  else if (h < 180) [r1, g1, b1] = [0, c, x];
  else if (h < 240) [r1, g1, b1] = [0, x, c];
  else if (h < 300) [r1, g1, b1] = [x, 0, c];
  else [r1, g1, b1] = [c, 0, x];
  return {
    r: (r1 + m) * 255,
    g: (g1 + m) * 255,
    b: (b1 + m) * 255,
  };
}

function _hslToRgb(h, s, l) {
  h = ((h % 360) + 360) % 360;
  s = Math.max(0, Math.min(1, s));
  l = Math.max(0, Math.min(1, l));
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = l - c / 2;
  let r1 = 0;
  let g1 = 0;
  let b1 = 0;
  if (h < 60) [r1, g1, b1] = [c, x, 0];
  else if (h < 120) [r1, g1, b1] = [x, c, 0];
  else if (h < 180) [r1, g1, b1] = [0, c, x];
  else if (h < 240) [r1, g1, b1] = [0, x, c];
  else if (h < 300) [r1, g1, b1] = [x, 0, c];
  else [r1, g1, b1] = [c, 0, x];
  return {
    r: (r1 + m) * 255,
    g: (g1 + m) * 255,
    b: (b1 + m) * 255,
  };
}

function _rgbToHsl(r, g, b) {
  r /= 255;
  g /= 255;
  b /= 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  const d = max - min;
  if (d === 0) return { h: 0, s: 0, l: Math.round(l * 100) };
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h = 0;
  if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
  else if (max === g) h = ((b - r) / d + 2) / 6;
  else h = ((r - g) / d + 4) / 6;
  return {
    h: Math.round(((h * 360) % 360 + 360) % 360),
    s: Math.round(s * 100),
    l: Math.round(l * 100),
  };
}

function _formatColor(hex, mode) {
  const norm = _normalizeHex(hex);
  if (!norm) return "";
  const { r, g, b } = _hexToRgb(norm);
  if (mode === "rgb") return `rgb(${r}, ${g}, ${b})`;
  if (mode === "hsl") {
    const { h, s, l } = _rgbToHsl(r, g, b);
    return `hsl(${h}, ${s}%, ${l}%)`;
  }
  return norm;
}

function _parseColorToHex(input) {
  if (typeof input !== "string") return null;
  const trimmed = input.trim();
  if (!trimmed) return "";

  const hex = _normalizeHex(trimmed);
  if (hex) return hex;

  const rgbMatch =
    /^(?:rgb\(\s*)?(\d{1,3})\s*[,\s]\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})(?:\s*\))?$/i.exec(
      trimmed
    );
  if (rgbMatch) {
    const r = Number(rgbMatch[1]);
    const g = Number(rgbMatch[2]);
    const b = Number(rgbMatch[3]);
    if ([r, g, b].every((n) => n >= 0 && n <= 255)) {
      return _rgbToHex(r, g, b);
    }
    return null;
  }

  const hslMatch =
    /^hsl\(\s*(-?\d+(?:\.\d+)?)(?:deg)?\s*[,\s]\s*(\d+(?:\.\d+)?)%\s*[,\s]\s*(\d+(?:\.\d+)?)%\s*\)$/i.exec(
      trimmed
    );
  if (hslMatch) {
    const h = Number(hslMatch[1]);
    const s = Number(hslMatch[2]) / 100;
    const l = Number(hslMatch[3]) / 100;
    if (s >= 0 && s <= 1 && l >= 0 && l <= 1) {
      const { r, g, b } = _hslToRgb(h, s, l);
      return _rgbToHex(r, g, b);
    }
    return null;
  }

  return null;
}

function _buildThemeFromConfig(config) {
  const customHex = _normalizeHex(config.case_color);
  if (customHex) {
    const lum = _relativeLuminance(customHex);
    const isLight = lum > 0.45;
    const isVeryLight = lum > 0.7;

    // Schaal de glans relatief aan de helderheid zodat lichte kleuren niet uitbranden
    const highlightPct = isVeryLight ? 14 : isLight ? 28 : 58;
    const midPct = isVeryLight ? 6 : isLight ? 12 : 20;
    const edgePct = isVeryLight ? -16 : isLight ? -26 : -44;
    const darkPct = isVeryLight ? -28 : isLight ? -42 : -68;
    const borderPct = isVeryLight ? -36 : isLight ? -52 : -78;

    const glossHighlight = _shadeHex(customHex, highlightPct);
    const glossMid = _shadeHex(customHex, midPct);
    const baseEdge = _shadeHex(customHex, edgePct);
    const darkBase = _shadeHex(customHex, darkPct);
    const border = _shadeHex(customHex, borderPct);

    const keyLight = isLight
      ? _shadeHex(customHex, -52)
      : _shadeHex(customHex, 78);
    const keyDark = isLight
      ? _shadeHex(customHex, -68)
      : _shadeHex(customHex, 55);

    return {
      background: `linear-gradient(135deg,
        ${glossHighlight} 0%,
        ${glossMid} 26%,
        ${customHex} 48%,
        ${baseEdge} 48.2%,
        ${darkBase} 100%)`,
      borderColor: border,
      brandSecondary: isLight ? _shadeHex(customHex, -65) : "#dce3ec",
      keyLight,
      keyDark,
      keyShadow: isLight ? "rgba(255, 255, 255, 0.35)" : "rgba(0, 0, 0, 0.45)",
    };
  }
  return KEYPAD_THEMES.dark;
}

class CcsMusdoKeypadCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._rendered = false;
  }

  static getConfigElement() {
    return document.createElement("ccsmusdo-keypad-card-editor");
  }

  static getStubConfig() {
    return {
      case_color: "",
      confirm_police: true,
      confirm_fire: true,
    };
  }

  setConfig(config) {
    this._config = {
      line1_entity: config.line1_entity || "sensor.ccs7100_toetsenpaneel_regel_1",
      line2_entity: config.line2_entity || "sensor.ccs7100_toetsenpaneel_regel_2",
      led_entity: config.led_entity || "sensor.ccs7100_toetsenpaneel_led_status",
      service_domain: config.service_domain || "ccsmusdo",
      service_name: config.service_name || "send_key",
      color_theme: config.color_theme || "dark",
      case_color: _normalizeHex(config.case_color) || "",
      confirm_police: config.confirm_police !== false,
      confirm_fire: config.confirm_fire !== false,
      preview: Boolean(config.preview),
    };
    if (!this._rendered) {
      this._render();
    }
    this._applyTheme();
    this._updateState();
  }

  set hass(hass) {
    this._hass = hass;
    this._updateState();
  }

  getCardSize() {
    return 6;
  }

  _sendKey(key, confirmText = null) {
    if (!this._hass) return;
    if (confirmText && !window.confirm(confirmText)) return;
    this._hass.callService(this._config.service_domain, this._config.service_name, {
      key,
    });
  }

  _norm(entityId, fallback = "") {
    const s = (this._hass?.states?.[entityId]?.state ?? "").trim();
    if (!s || s === "unavailable" || s === "unknown") return fallback;
    return s;
  }

  _isPreviewContext() {
    return Boolean(
      this._config?.preview ||
      this.hasAttribute("preview") ||
      this.closest?.("hui-card-preview, ha-card-picker, .preview")
    );
  }

  _applyTheme() {
    if (!this._rendered) return;
    const theme = _buildThemeFromConfig(this._config);
    const card = this.shadowRoot.querySelector(".card");
    if (card) {
      card.style.background = theme.background;
      card.style.boxShadow = `0 8px 24px rgba(0,0,0,0.45), inset 0 0 0 2px ${theme.borderColor}`;
      card.style.setProperty("--key-light", theme.keyLight);
      card.style.setProperty("--key-dark", theme.keyDark);
      card.style.setProperty("--key-shadow", theme.keyShadow);
    }
    const brandSec = this.shadowRoot.getElementById("brand-secondary");
    if (brandSec) {
      brandSec.style.color = theme.brandSecondary;
    }
  }

  _renderLcdLine(el, text) {
    if (!el) return;
    el.textContent = "";
    const parts = text.split("[^]");
    parts.forEach((part, idx) => {
      if (part) {
        el.appendChild(document.createTextNode(part));
      }
      if (idx < parts.length - 1) {
        el.appendChild(document.createTextNode("["));

        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("width", "11");
        svg.setAttribute("height", "11");
        svg.style.display = "inline-block";
        svg.style.verticalAlign = "-1px";
        svg.style.margin = "0 0.5px";

        const path = document.createElementNS(ns, "path");
        path.setAttribute("fill", "currentColor");
        path.setAttribute("d", "M19 7v5H9V8l-5 5 5 5v-4h12V7z");
        svg.appendChild(path);

        el.appendChild(svg);
        el.appendChild(document.createTextNode("]"));
      }
    });
  }

  _updateState() {
    if (!this._rendered) return;

    const isPreview = this._isPreviewContext();
    const r1 = this._norm(
      this._config.line1_entity,
      isPreview ? "20/12/2026" : ""
    );
    const r2 = this._norm(
      this._config.line2_entity,
      isPreview ? "21:13" : ""
    );
    const isClock =
      /^\d{2}\/\d{2}\/\d{4}$/.test(r1) && /^\d{2}:\d{2}(:\d{2})?$/.test(r2);

    const line1El = this.shadowRoot.getElementById("lcd-r1");
    const line2El = this.shadowRoot.getElementById("lcd-r2");
    if (line1El && line2El) {
      this._renderLcdLine(line1El, r1);
      this._renderLcdLine(line2El, r2);
      const align = isClock ? "center" : "left";
      line1El.style.textAlign = align;
      line2El.style.textAlign = align;
    }

    const raw = (this._hass?.states?.[this._config.led_entity]?.state || "").trim();
    const lower = raw.toLowerCase();
    const byte = parseInt(raw.split(/\s+/)[0], 16);

    const okOn = !Number.isNaN(byte)
      ? (byte & 0x04) !== 0
      : lower.includes("groen") || lower.includes("ok") || lower.includes("ready");

    const lockOn = !Number.isNaN(byte)
      ? (byte & 0x02) !== 0
      : lower.includes("rood") ||
      lower.includes("alarm") ||
      lower.includes("arm") ||
      lower.includes("ingeschakeld");

    const warnOn = !Number.isNaN(byte)
      ? (byte & 0x01) !== 0
      : lower.includes("geel") ||
      lower.includes("storing") ||
      lower.includes("warn") ||
      lower.includes("fault");

    const setLed = (id, on, color) => {
      const el = this.shadowRoot.getElementById(id);
      if (!el) return;
      el.style.opacity = on ? "1" : "0.25";
      el.style.filter = on ? `drop-shadow(0 0 5px ${color})` : "none";
    };

    setLed("led-ok", isPreview && !raw ? true : okOn, "#76ff03");
    setLed("led-lock", lockOn, "#ff3d00");
    setLed("led-warn", warnOn, "#ffc400");
  }

  _render() {
    this._rendered = true;
    const theme = _buildThemeFromConfig(this._config);

    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          width: 100%;
        }
        .card {
          --key-light: ${theme.keyLight};
          --key-dark: ${theme.keyDark};
          --key-shadow: ${theme.keyShadow};
          padding: 0;
          border-radius: 10px;
          overflow: hidden;
          background: ${theme.background};
          box-shadow: 0 8px 24px rgba(0,0,0,0.45), inset 0 0 0 2px ${theme.borderColor};
          aspect-ratio: 1 / 1;
          width: 100%;
          max-width: 420px;
          margin: 0 auto;
          box-sizing: border-box;
        }
        .grid {
          display: grid;
          grid-template-areas:
            "brand brand brand brand brand"
            "left  lcd   lcd   lcd   right"
            "esc   lcd   lcd   lcd   enter"
            "f1    n1    n2    n3    led_ok"
            "f2    n4    n5    n6    led_lock"
            "f3    n7    n8    n9    led_warn"
            "pol   empty n0    emp2  fire";
          grid-template-columns: 18% 21% 22% 21% 18%;
          grid-template-rows: 13% 11% 12% 13% 13% 13% 25%;
          width: 100%;
          height: 100%;
          align-items: center;
          justify-items: center;
        }
        .brand {
          grid-area: brand;
          font-family: sans-serif;
          font-weight: 800;
          font-size: 20px;
          letter-spacing: 0.5px;
          margin-top: 5%;
        }
        .lcd-wrap {
          grid-area: lcd;
          width: 80%;
          height: 70%;
          display: flex;
          align-items: center;
          justify-content: center;
        }
        .lcd {
          width: 100%;
          min-width: 0;
          min-height: 78%;
          background: linear-gradient(180deg, #4b77be 0%, #2c528f 100%);
          border: 2px solid #8eb4e6;
          border-radius: 3px;
          box-shadow: inset 0 0 10px rgba(0,0,0,0.45);
          padding: 5px 7px;
          box-sizing: border-box;
          display: flex;
          flex-direction: column;
          justify-content: center;
          gap: 2px;
          font-family: 'Courier New', monospace;
          font-size: clamp(9.5px, 2.6vw, 12.5px);
          line-height: 1.2;
          color: #eef6ff;
          text-shadow: 0 0 4px rgba(200,230,255,0.6);
          overflow: hidden;
        }
        .lcd-line {
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
          min-height: 1.2em;
        }
        button {
          border: none;
          background: transparent;
          box-shadow: none;
          padding: 0;
          margin: 0;
          cursor: pointer;
          display: flex;
          align-items: center;
          justify-content: center;
          transition: transform 0.08s ease, opacity 0.1s ease;
          -webkit-tap-highlight-color: transparent;
        }
        button:active {
          transform: scale(0.92);
          opacity: 0.75;
        }
        .nav {
          width: 42px;
          height: 34px;
          color: var(--key-light);
          filter: drop-shadow(0 1px 1px var(--key-shadow));
        }
        .nav[data-key="right"],
        .nav[data-key="enter"] {
          color: var(--key-dark);
        }
        .nav svg {
          stroke: currentColor;
        }
        .fn {
          width: 44px;
          height: 36px;
          color: var(--key-light);
          text-shadow: 0 1px 1px var(--key-shadow);
          font-weight: 700;
          font-size: 16px;
          font-family: sans-serif;
        }
        .num {
          width: 48px;
          height: 40px;
          color: var(--key-light);
          text-shadow: 0 1px 1px var(--key-shadow);
          font-weight: 800;
          font-size: 26px;
          font-family: sans-serif;
        }
        .num[data-key="3"],
        .num[data-key="5"],
        .num[data-key="6"],
        .num[data-key="8"],
        .num[data-key="9"],
        .num[data-key="0"] {
          color: var(--key-dark);
        }
        .emergency {
          width: 44px;
          height: 44px;
        }
        .n0 {
          margin-bottom: 50%;
        }
        .led {
          display: flex;
          align-items: center;
          justify-content: center;
        }
      </style>

      <div class="card">
        <div class="grid">
          <div class="brand">
            <span style="color:#f26522;">ccs</span><span id="brand-secondary" style="color:${theme.brandSecondary};">MuSDO</span>
          </div>

          <div class="lcd-wrap">
            <div class="lcd">
              <div id="lcd-r1" class="lcd-line"></div>
              <div id="lcd-r2" class="lcd-line"></div>
            </div>
          </div>

          <button class="nav" style="grid-area:left" data-key="left" aria-label="Left">
            <svg viewBox="0 0 24 24" width="26" fill="currentColor"><path d="M20 10H10V6l-6 6 6 6v-4h10z"/></svg>
          </button>
          <button class="nav" style="grid-area:right" data-key="right" aria-label="Right">
            <svg viewBox="0 0 24 24" width="26" fill="currentColor"><path d="M4 10h10V6l6 6-6 6v-4H4z"/></svg>
          </button>
          <button class="nav" style="grid-area:esc" data-key="esc" aria-label="Esc">
            <svg viewBox="0 0 24 24" width="26" fill="none" stroke="currentColor" stroke-width="2">
              <rect x="3" y="4" width="18" height="16" rx="3" fill="none"/>
              <path fill="none" d="M15 12H7m0 0l3-3m-3 3l3 3"/>
            </svg>
          </button>
          <button class="nav" style="grid-area:enter" data-key="enter" aria-label="Enter">
            <svg viewBox="0 0 24 24" width="26" fill="currentColor"><path d="M19 7v5H9V8l-5 5 5 5v-4h12V7z"/></svg>
          </button>

          <button class="fn" style="grid-area:f1" data-key="f1">F1</button>
          <button class="fn" style="grid-area:f2" data-key="f2">F2</button>
          <button class="fn" style="grid-area:f3" data-key="f3">F3</button>

          <button class="num" style="grid-area:n1" data-key="1">1</button>
          <button class="num" style="grid-area:n2" data-key="2">2</button>
          <button class="num" style="grid-area:n3" data-key="3">3</button>
          <button class="num" style="grid-area:n4" data-key="4">4</button>
          <button class="num" style="grid-area:n5" data-key="5">5</button>
          <button class="num" style="grid-area:n6" data-key="6">6</button>
          <button class="num" style="grid-area:n7" data-key="7">7</button>
          <button class="num" style="grid-area:n8" data-key="8">8</button>
          <button class="num" style="grid-area:n9" data-key="9">9</button>
          <button class="num n0" style="grid-area:n0" data-key="0">0</button>

          <div class="led" style="grid-area:led_ok">
            <svg id="led-ok" viewBox="0 0 24 24" width="24" style="opacity:0.25">
              <path fill="none" stroke="#76ff03" stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round" d="M5.5 13.5 L10 18 L19.5 5.5"/>
            </svg>
          </div>
          <div class="led" style="grid-area:led_lock">
            <svg id="led-lock" viewBox="0 0 24 24" width="22" style="opacity:0.25">
              <path fill="#ff3d00" fill-rule="evenodd" d="M17 8.5V6.5a5 5 0 0 0-10 0v2H6a2 2 0 0 0-2 2v9.5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10.5a2 2 0 0 0-2-2h-1zm-7.5-2a2.5 2.5 0 0 1 5 0v2h-5v-2zm2.5 5.6a1.4 1.4 0 0 0-.6 2.67L10.8 18.6h2.4l-.5-1.93A1.4 1.4 0 0 0 12 12.1z"/>
            </svg>
          </div>
          <div class="led" style="grid-area:led_warn">
            <svg id="led-warn" viewBox="0 0 24 24" width="24" style="opacity:0.25">
              <path fill="none" stroke="#ffc400" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M12 3.2 L22 20.4 H2 Z"/>
              <path fill="none" stroke="#ffc400" stroke-width="2.3" stroke-linecap="round" d="M12 9.2 V14.2"/>
              <circle cx="12" cy="17.5" r="1.35" fill="#ffc400"/>
            </svg>
          </div>

          <button class="emergency" style="grid-area:pol" data-key="police" aria-label="Politie">
            <svg viewBox="0 0 201 201" width="44" height="44" style="display:block">
              <path fill="rgb(40,138,217)" d="M 118.5 69 L 121 69.5 L 118.5 70 Z M 72.5 100 L 73.5 102 L 71 101.5 Z"/>
              <path fill="rgb(33,150,243)" d="M 94 19 Q 100.3 20.1 104 25.5 Q 108.8 31.2 109 41.5 L 107.5 41 L 102 39 L 102 51.5 L 101 54.5 L 97 61.5 L 83 77.5 Q 78.8 84.8 79 96.5 Q 81.5 98 80 103.5 L 87.5 115 L 89.5 116 L 90 110.5 L 89 109.5 L 89 99.5 L 93 90.5 L 111 70.5 L 114 64.5 L 115 53.5 L 114 51 L 122 56.5 Q 127.5 61.5 126 73.5 L 124 72.5 L 122.5 70 L 118.5 69 L 119 70.5 L 120 79.5 Q 117.6 89.6 110.5 95 L 101 103.5 L 96 112.5 L 96 122.5 L 98 126.5 L 92 130.5 Q 89.7 133.7 91 140.5 L 94.5 145 Q 97.2 147.8 103.5 147 L 109 143.5 Q 111.8 140.8 111 134.5 L 106.5 128 L 103 126.5 Q 103.6 120.6 107.5 118 Q 118.7 112.2 126 102.5 Q 131 96.5 130.5 85 L 163 107.5 Q 164.3 114.8 159.5 116 L 112.5 155 L 111 154.5 L 106.5 160 L 100 165.5 L 100 172.5 L 101.5 173 L 103 173.5 L 106.5 169 L 162.5 123 L 163 128.5 L 100.5 181 L 38 128.5 L 38 106.5 L 40.5 104 L 60.5 91 L 66.5 99 L 73.5 102 L 72 99.5 Q 66.7 91.3 67 77.5 Q 69.1 67.1 75 60.5 L 93 42.5 Q 97.7 36.6 96 24.5 L 94 19 Z"/>
            </svg>
          </button>

          <button class="emergency" style="grid-area:fire" data-key="fire" aria-label="Brand">
            <svg viewBox="0 0 600 600" width="44" height="44" style="display:block">
              <path fill="rgb(255,87,34)" d="M 303.5 63 L 306 64.5 L 299 77.5 L 291 98.5 L 287 115.5 L 286 132.5 L 287 133.5 L 287 142.5 L 290 156.5 L 298 178.5 L 311 199.5 L 311 201.5 L 334 234.5 L 354 271.5 L 358 284.5 L 359 295.5 L 360 296.5 L 360 322.5 L 357 334.5 L 357 339.5 Q 358.3 342.3 359.5 340 L 362 338.5 Q 375 321 382 297.5 L 386 277.5 L 386 250.5 L 384 241 Q 403.4 245.4 419 254.5 L 418 255.5 L 417 276.5 L 414 292.5 L 411 304.5 L 401 331.5 Q 381.2 375.2 347.5 405 Q 329.3 421.8 305.5 433 L 291 423.5 Q 307.9 404.4 316 376.5 L 319 361.5 L 319 334.5 L 315 314.5 L 308 294.5 L 292 266.5 L 274 242.5 L 257 210.5 L 251 189.5 L 250 168.5 L 249 167.5 L 250 166.5 L 250 154.5 L 252 143.5 L 259 122.5 Q 273.3 91.3 296.5 69 L 303.5 63 Z M 344.5 168 L 360.5 169 L 361.5 170 L 388.5 173 L 416.5 179 L 423.5 182 L 427.5 182 Q 455.3 190.2 479.5 202 L 509 220 L 509 244.5 L 508 245.5 L 508 256.5 L 507 257.5 L 506 273.5 L 499 308.5 L 494 326.5 Q 479.8 373.3 454.5 409 L 432 382 Q 429.3 383.1 430 380.5 L 421 369.5 L 437 339.5 L 450 302.5 L 455 282.5 L 457 264.5 L 458 263.5 L 460 226 L 435.5 214 L 416.5 207 L 386.5 199 L 365.5 196 L 360 192.5 L 344.5 168 Z M 219.5 174 L 224 174.5 L 221 181.5 L 218 202 L 210.5 203 L 178.5 214 L 154 226 L 154 244.5 L 155 245.5 L 156 265.5 L 161 287.5 L 161 289.5 L 165 306.5 L 174 332.5 L 193 370.5 L 159.5 409 Q 157.3 409.8 158 407.5 Q 134.1 372.4 120 327.5 L 113 300.5 L 108 274.5 L 107 260.5 L 106 259.5 L 106 248.5 L 105 247.5 L 105 222.5 L 104 221.5 L 128.5 205 L 154.5 193 L 186.5 182 L 219.5 174 Z M 221.5 243 Q 223.8 242.3 223 244.5 L 234 266.5 L 270 318.5 L 278 333.5 L 287 359.5 L 289 381.5 L 288 382.5 L 287 396.5 L 280.5 416 Q 263.5 404 250 388.5 L 246 382 L 243 380.5 Q 222 355.5 209 322.5 L 200 293.5 L 197 277.5 L 195 254.5 L 221.5 243 Z M 236.5 424 Q 265.7 455.3 307.5 474 Q 348.3 454.8 377.5 424 L 381 430 L 385 432.5 L 399 450 Q 401.7 448.9 401 451.5 L 411 463.5 L 391.5 482 L 390 481.5 L 383.5 489 L 344.5 516 L 321.5 528 L 308.5 533 L 305.5 533 Q 244.5 508 203 463.5 L 236.5 424 Z"/>
            </svg>
          </button>
        </div>
      </div>
    `;

    this.shadowRoot.querySelectorAll("button[data-key]").forEach((btn) => {
      btn.addEventListener("click", (ev) => {
        if (this._isPreviewContext()) {
          ev.preventDefault();
          return;
        }
        const key = btn.dataset.key;
        if (key === "police" && this._config.confirm_police) {
          this._sendKey(key, "Weet je zeker dat je de politietoets wilt indrukken?");
        } else if (key === "fire" && this._config.confirm_fire) {
          this._sendKey(key, "Weet je zeker dat je de brandtoets wilt indrukken?");
        } else {
          this._sendKey(key);
        }
      });
    });
  }
}

class CcsMusdoKeypadCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._rendered = false;
    this._hsv = { h: 214, s: 0.2, v: 0.23 };
    this._colorMode = "hex"; // "hex" | "rgb" | "hsl"
    this._draggingWheel = false;
    this._wheelRaf = null;
    this._pendingHex = null;
    this._colorInvalid = false;
  }

  setConfig(config) {
    const normHex = _normalizeHex(config.case_color) || "";
    this._config = {
      ...config,
      case_color: normHex,
      confirm_police: config.confirm_police !== false,
      confirm_fire: config.confirm_fire !== false,
    };
    if (normHex && !this._draggingWheel) {
      const { r, g, b } = _hexToRgb(normHex);
      this._hsv = _rgbToHsv(r, g, b);
    }
    this._colorInvalid = false;
    this._syncValues();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._rendered) {
      this._render();
    }
  }

  _emitConfig(next) {
    this._config = next;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: next },
        bubbles: true,
        composed: true,
      })
    );
  }

  _scheduleHexEmit(hex) {
    this._pendingHex = hex;
    if (this._wheelRaf !== null) return;
    this._wheelRaf = requestAnimationFrame(() => {
      this._wheelRaf = null;
      if (this._pendingHex === null) return;
      const nextHex = this._pendingHex;
      this._pendingHex = null;
      this._colorInvalid = false;
      this._emitConfig({ ...this._config, case_color: nextHex });
      this._syncValues();
    });
  }

  _drawWheelCanvas() {
    const canvas = this.shadowRoot.getElementById("rgb_wheel");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const size = canvas.width;
    const cx = size / 2;
    const cy = size / 2;
    const radius = size / 2 - 1;

    ctx.clearRect(0, 0, size, size);

    for (let angle = 0; angle < 360; angle += 1) {
      const startAngle = ((angle - 1) * Math.PI) / 180;
      const endAngle = ((angle + 1) * Math.PI) / 180;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.arc(cx, cy, radius, startAngle, endAngle);
      ctx.closePath();
      ctx.fillStyle = `hsl(${angle}, 100%, 50%)`;
      ctx.fill();
    }

    const satGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius);
    satGrad.addColorStop(0, "rgba(255, 255, 255, 1)");
    satGrad.addColorStop(1, "rgba(255, 255, 255, 0)");
    ctx.fillStyle = satGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.fill();
  }

  _updateFromWheelPointer(clientX, clientY) {
    const canvas = this.shadowRoot.getElementById("rgb_wheel");
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;

    const cx = rect.width / 2;
    const cy = rect.height / 2;
    const radius = Math.min(cx, cy);
    const dx = clientX - rect.left - cx;
    const dy = clientY - rect.top - cy;

    const dist = Math.min(radius, Math.hypot(dx, dy));
    const sat = radius > 0 ? dist / radius : 0;
    const hue = ((Math.atan2(dy, dx) * 180) / Math.PI + 360) % 360;
    const val = Math.max(0.05, this._hsv.v);

    this._hsv = { h: hue, s: sat, v: val };
    const { r, g, b } = _hsvToRgb(this._hsv.h, this._hsv.s, this._hsv.v);
    const hex = _rgbToHex(r, g, b);
    this._scheduleHexEmit(hex);
  }

  _render() {
    if (!this._hass || this._rendered) return;
    this._rendered = true;

    this.shadowRoot.innerHTML = `
      <style>
        .editor {
          display: flex;
          flex-direction: column;
          gap: 12px;
          padding: 4px 0;
        }
        .section-title {
          font-size: 12px;
          font-weight: 600;
          text-transform: uppercase;
          letter-spacing: 0.06em;
          color: var(--secondary-text-color);
          padding: 0 2px;
        }
        .panel {
          border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.12));
          border-radius: 10px;
          background: var(--secondary-background-color, rgba(255, 255, 255, 0.03));
          overflow: hidden;
        }
        .row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 16px;
          padding: 12px 14px;
          min-height: 56px;
          box-sizing: border-box;
        }
        .color-row {
          flex-direction: column;
          align-items: stretch;
          gap: 12px;
        }
        .color-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 12px;
        }
        .row + .row {
          border-top: 1px solid var(--divider-color, rgba(255, 255, 255, 0.08));
        }
        .text {
          display: flex;
          flex-direction: column;
          justify-content: center;
          gap: 2px;
          min-width: 0;
        }
        .label {
          font-size: 14px;
          font-weight: 500;
          line-height: 1.3;
          color: var(--primary-text-color);
        }
        .desc {
          font-size: 12px;
          line-height: 1.3;
          color: var(--secondary-text-color);
        }
        .color-controls {
          display: flex;
          align-items: center;
          gap: 8px;
          flex: 0 0 auto;
        }
        .swatch {
          width: 24px;
          height: 24px;
          border-radius: 50%;
          border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.3));
          background: #2f343b;
        }
        .reset-btn {
          padding: 6px 10px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.2));
          background: var(--card-background-color, #1c1c1c);
          color: var(--primary-text-color);
          font-size: 12px;
          cursor: pointer;
        }
        .color-text-row {
          width: 100%;
          display: flex;
          align-items: center;
          gap: 8px;
        }
        .mode-select {
          padding: 6px 8px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.2));
          background: var(--card-background-color, #1c1c1c);
          color: var(--primary-text-color);
          font-size: 12px;
          cursor: pointer;
        }
        .color-input {
          flex: 1 1 auto;
          min-width: 0;
          padding: 7px 10px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.2));
          background: var(--card-background-color, #1c1c1c);
          color: var(--primary-text-color);
          font-family: monospace;
          font-size: 12px;
          box-sizing: border-box;
        }
        .color-input.invalid {
          border-color: var(--error-color, #ef5350);
        }
        .picker-body {
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 12px;
        }
        .wheel-wrap {
          position: relative;
          width: 168px;
          height: 168px;
          touch-action: none;
          user-select: none;
        }
        #rgb_wheel {
          display: block;
          width: 168px;
          height: 168px;
          border-radius: 50%;
          box-shadow: 0 0 0 1px var(--divider-color, rgba(255, 255, 255, 0.2));
          cursor: crosshair;
          transition: filter 0.05s linear;
        }
        .wheel-thumb {
          position: absolute;
          width: 14px;
          height: 14px;
          border-radius: 50%;
          border: 2px solid #ffffff;
          box-shadow: 0 0 0 1.5px rgba(0, 0, 0, 0.75);
          transform: translate(-50%, -50%);
          pointer-events: none;
          left: 50%;
          top: 50%;
        }
        .slider-row {
          width: 100%;
          display: flex;
          align-items: center;
          gap: 10px;
        }
        .slider-label {
          font-size: 12px;
          color: var(--secondary-text-color);
          min-width: 72px;
        }
        input[type="range"] {
          flex: 1 1 auto;
          margin: 0;
          accent-color: var(--primary-color, #03a9f4);
          cursor: pointer;
        }
        .slider-val {
          font-family: monospace;
          font-size: 12px;
          color: var(--secondary-text-color);
          min-width: 38px;
          text-align: right;
        }
        ha-switch {
          flex: 0 0 auto;
          margin: 0;
          padding: 0;
        }
      </style>
      <div class="editor">
        <div class="section-title">Uiterlijk</div>
        <div class="panel">
          <div class="row color-row">
            <div class="color-header">
              <div class="text">
                <span class="label">Kleur behuizing</span>
                <span class="desc">Kies via wiel, helderheid of tekst (HEX, RGB, HSL)</span>
              </div>
              <div class="color-controls">
                <span class="swatch" id="case_color_swatch" aria-hidden="true"></span>
                <button type="button" class="reset-btn" id="reset_color">Reset</button>
              </div>
            </div>
            <div class="color-text-row">
              <select class="mode-select" id="color_mode" aria-label="Kleurformaat">
                <option value="hex">HEX</option>
                <option value="rgb">RGB</option>
                <option value="hsl">HSL</option>
              </select>
              <input
                type="text"
                class="color-input"
                id="case_color_text"
                placeholder="#2f343b, rgb(47, 52, 59) of hsl(215, 11%, 21%)"
                aria-label="Kleurwaarde als tekst"
              />
            </div>
            <div class="picker-body">
              <div class="wheel-wrap" id="wheel_wrap">
                <canvas id="rgb_wheel" width="168" height="168" aria-label="RGB kleurwiel"></canvas>
                <div class="wheel-thumb" id="wheel_thumb"></div>
              </div>
              <div class="slider-row">
                <span class="slider-label">Helderheid</span>
                <input type="range" id="case_value" min="0" max="100" value="23" aria-label="Helderheid" />
                <span class="slider-val" id="case_value_label">23%</span>
              </div>
            </div>
          </div>
        </div>

        <div class="section-title">Beveiliging</div>
        <div class="panel">
          <div class="row">
            <div class="text">
              <span class="label">Bevestiging bij politietoets</span>
              <span class="desc">Vraag om bevestiging voor je het signaal verstuurt</span>
            </div>
            <ha-switch id="confirm_police"></ha-switch>
          </div>
          <div class="row">
            <div class="text">
              <span class="label">Bevestiging bij brandtoets</span>
              <span class="desc">Vraag om bevestiging voor je het signaal verstuurt</span>
            </div>
            <ha-switch id="confirm_fire"></ha-switch>
          </div>
        </div>
      </div>
    `;

    this._drawWheelCanvas();

    const canvas = this.shadowRoot.getElementById("rgb_wheel");
    const valueSlider = this.shadowRoot.getElementById("case_value");
    const resetBtn = this.shadowRoot.getElementById("reset_color");
    const modeSelect = this.shadowRoot.getElementById("color_mode");
    const textInput = this.shadowRoot.getElementById("case_color_text");

    if (canvas) {
      canvas.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        this._draggingWheel = true;
        canvas.setPointerCapture?.(ev.pointerId);
        this._updateFromWheelPointer(ev.clientX, ev.clientY);
      });
      canvas.addEventListener("pointermove", (ev) => {
        if (!this._draggingWheel) return;
        this._updateFromWheelPointer(ev.clientX, ev.clientY);
      });
      const stopDrag = (ev) => {
        if (!this._draggingWheel) return;
        this._draggingWheel = false;
        if (canvas.hasPointerCapture?.(ev.pointerId)) {
          canvas.releasePointerCapture(ev.pointerId);
        }
      };
      canvas.addEventListener("pointerup", stopDrag);
      canvas.addEventListener("pointercancel", stopDrag);
    }

    if (valueSlider) {
      valueSlider.addEventListener("input", () => {
        const val = Number(valueSlider.value) / 100;
        this._hsv = { ...this._hsv, v: val };
        const { r, g, b } = _hsvToRgb(this._hsv.h, this._hsv.s, this._hsv.v);
        const hex = _rgbToHex(r, g, b);
        this._colorInvalid = false;
        this._emitConfig({ ...this._config, case_color: hex });
        this._syncValues();
      });
    }

    if (modeSelect) {
      modeSelect.addEventListener("change", () => {
        this._colorMode = modeSelect.value;
        this._syncValues(true);
      });
    }

    if (textInput) {
      const applyText = (forceFormat = false) => {
        const parsed = _parseColorToHex(textInput.value);
        if (parsed === null) {
          this._colorInvalid = true;
          textInput.classList.add("invalid");
          return;
        }
        this._colorInvalid = false;
        textInput.classList.remove("invalid");
        if (parsed) {
          const { r, g, b } = _hexToRgb(parsed);
          this._hsv = _rgbToHsv(r, g, b);
        }
        this._emitConfig({ ...this._config, case_color: parsed });
        this._syncValues(forceFormat);
      };

      textInput.addEventListener("input", () => applyText(false));
      textInput.addEventListener("change", () => applyText(true));
      textInput.addEventListener("blur", () => applyText(true));
    }

    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        this._hsv = { h: 214, s: 0.2, v: 0.23 };
        this._colorInvalid = false;
        this._emitConfig({ ...this._config, case_color: "" });
        this._syncValues(true);
      });
    }

    ["confirm_police", "confirm_fire"].forEach((key) => {
      const el = this.shadowRoot.getElementById(key);
      if (!el) return;
      el.addEventListener("change", () => {
        this._emitConfig({ ...this._config, [key]: Boolean(el.checked) });
      });
    });

    this._syncValues(true);
  }

  _syncValues(forceTextSync = false) {
    if (!this._rendered) return;
    const canvas = this.shadowRoot.getElementById("rgb_wheel");
    const thumb = this.shadowRoot.getElementById("wheel_thumb");
    const swatch = this.shadowRoot.getElementById("case_color_swatch");
    const modeSelect = this.shadowRoot.getElementById("color_mode");
    const textInput = this.shadowRoot.getElementById("case_color_text");
    const valueSlider = this.shadowRoot.getElementById("case_value");
    const valueLabel = this.shadowRoot.getElementById("case_value_label");

    const activeHex = _normalizeHex(this._config.case_color);
    const pct = Math.round(this._hsv.v * 100);

    if (modeSelect && modeSelect.value !== this._colorMode) {
      modeSelect.value = this._colorMode;
    }

    if (canvas) {
      canvas.style.filter = `brightness(${Math.max(0.15, this._hsv.v)})`;
    }
    if (thumb) {
      const rad = (this._hsv.h * Math.PI) / 180;
      const maxRadius = 83;
      const dist = this._hsv.s * maxRadius;
      const x = 84 + Math.cos(rad) * dist;
      const y = 84 + Math.sin(rad) * dist;
      thumb.style.left = `${x}px`;
      thumb.style.top = `${y}px`;
      thumb.style.background = activeHex || "#2f343b";
    }
    if (swatch) {
      swatch.style.background = activeHex || "#2f343b";
    }
    if (textInput) {
      textInput.classList.toggle("invalid", this._colorInvalid);
      const isFocused = this.shadowRoot.activeElement === textInput;
      if (forceTextSync || (!isFocused && !this._colorInvalid)) {
        textInput.value = activeHex ? _formatColor(activeHex, this._colorMode) : "";
      }
    }
    if (valueSlider && Number(valueSlider.value) !== pct) {
      valueSlider.value = String(pct);
    }
    if (valueLabel) {
      valueLabel.textContent = `${pct}%`;
    }

    ["confirm_police", "confirm_fire"].forEach((key) => {
      const el = this.shadowRoot.getElementById(key);
      if (el && el.checked !== Boolean(this._config[key])) {
        el.checked = Boolean(this._config[key]);
      }
    });
  }
}

customElements.define("ccsmusdo-keypad-card", CcsMusdoKeypadCard);
customElements.define("ccsmusdo-keypad-card-editor", CcsMusdoKeypadCardEditor);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "ccsmusdo-keypad-card",
  name: "ccsMuSDO Keypad Card",
  description: "Virtueel toetsenpaneel voor de ccsMuSDO.",
  preview: true,
});