/**
 * 主题切换：浅色 / 深色双模式。
 *
 * 机制（与参考实现一致）：
 * 1. 状态：`<html data-theme="light|dark">` 单一属性承载主题，同时同步 style.colorScheme；
 * 2. 变量：styles.css 里 :root 定义浅色变量，[data-theme="dark"] 整组覆盖为深色变量；
 * 3. 下发：applyThemeDom() 统一写入属性，并同步所有 <theme-toggle> 组件的 value；
 * 4. 持久化：localStorage 键 ca-theme 记录用户选择；无记录时跟随系统配色；
 * 5. 过渡：document.startViewTransition + 以点击点为圆心的圆形扩散，不支持时瞬时切换。
 */

const STORAGE_KEY = "ca-theme";
export const THEME_LIGHT = "light";
export const THEME_DARK = "dark";

/** 任意输入收敛为两种合法主题之一 */
export function normalizeTheme(value) {
  return value === THEME_DARK ? THEME_DARK : THEME_LIGHT;
}

/** 是否为已显式保存的合法主题 */
export function isStoredTheme(value) {
  return value === THEME_LIGHT || value === THEME_DARK;
}

/** 取反：浅色 ↔ 深色 */
export function nextTheme(current) {
  return normalizeTheme(current) === THEME_DARK ? THEME_LIGHT : THEME_DARK;
}

/**
 * 首屏主题判定：有显式记录用记录，否则跟随系统。
 * 旧版本的 "system" 等取值视为无记录，交给系统配色决定。
 */
export function resolveInitialTheme(stored, prefersDark) {
  if (isStoredTheme(stored)) return stored;
  return prefersDark ? THEME_DARK : THEME_LIGHT;
}

export function readStoredTheme(storage) {
  try {
    return storage ? storage.getItem(STORAGE_KEY) : null;
  } catch {
    return null;
  }
}

export function writeStoredTheme(storage, theme) {
  try {
    if (!storage) return false;
    storage.setItem(STORAGE_KEY, normalizeTheme(theme));
    return true;
  } catch {
    return false;
  }
}

/** 供外部读取当前偏好；无记录时返回空串表示“跟随系统” */
export function getThemePreference() {
  return readStoredTheme(window.localStorage) || "";
}

function prefersDarkScheme() {
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function prefersReducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** 唯一写入点：属性 + colorScheme + 所有开关组件 */
function applyThemeDom(theme) {
  const value = normalizeTheme(theme);
  const root = document.documentElement;
  root.setAttribute("data-theme", value);
  root.style.colorScheme = value;
  document.querySelectorAll("theme-toggle").forEach((toggle) => {
    toggle.value = value;
  });
}

let activeTransition = null;

/** 视图过渡需要整页快照，页面元素过多时开销明显，超过阈值改为直接切换 */
const VT_ELEMENT_BUDGET = 900;

function shouldUseViewTransition() {
  if (prefersReducedMotion()) return false;
  if (typeof document.startViewTransition !== "function") return false;
  return document.querySelectorAll("*").length <= VT_ELEMENT_BUDGET;
}

/**
 * 切换主题：先落存储，再用视图过渡做圆形扩散。
 * @param {"light"|"dark"} next 目标主题
 * @param {{x:number,y:number}|null} point 扩散圆心（点击坐标），缺省取右上角
 */
export function setSiteTheme(next, point) {
  const value = normalizeTheme(next);
  writeStoredTheme(window.localStorage, value);

  // 不支持视图过渡、用户要求减少动效、或页面过重时，直接切换
  if (!shouldUseViewTransition()) {
    applyThemeDom(value);
    return;
  }

  if (activeTransition) {
    try {
      activeTransition.skipTransition();
    } catch {
      /* 过渡已被浏览器回收，忽略 */
    }
    activeTransition = null;
  }

  const root = document.documentElement;
  const width = root.clientWidth || window.innerWidth;
  const height = root.clientHeight || window.innerHeight;
  const originX = point && Number.isFinite(point.x) ? point.x : width - 90;
  const originY = point && Number.isFinite(point.y) ? point.y : 28;
  const radius =
    Math.hypot(Math.max(originX, width - originX), Math.max(originY, height - originY)) || 1;

  root.setAttribute("data-theme-vt", "");
  try {
    const transition = document.startViewTransition(() => applyThemeDom(value));
    activeTransition = transition;
    transition.ready
      .then(() => {
        if (activeTransition !== transition) return;
        root.animate(
          {
            clipPath: [
              `circle(0px at ${originX}px ${originY}px)`,
              `circle(${radius}px at ${originX}px ${originY}px)`,
            ],
          },
          {
            duration: 420,
            easing: "cubic-bezier(0.4, 0, 0.5, 1)",
            fill: "forwards",
            pseudoElement: "::view-transition-new(root)",
          },
        );
      })
      .catch(() => {
        applyThemeDom(value);
        root.removeAttribute("data-theme-vt");
      });
    transition.finished.finally(() => {
      if (activeTransition === transition) {
        activeTransition = null;
        root.removeAttribute("data-theme-vt");
      }
    });
  } catch {
    applyThemeDom(value);
    root.removeAttribute("data-theme-vt");
  }
}

/* ---------------- 日夜开关组件 ---------------- */

const TOGGLE_TEMPLATE = `
<style>
  :host {
    display: inline-grid;
    place-items: center;
    flex: 0 0 auto;
    vertical-align: middle;
    line-height: 0;
    border-radius: 99em;
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }
  :host(:focus-visible) { outline: 2px solid currentColor; outline-offset: 3px; }
  *, *::before, *::after { box-sizing: border-box; }

  .track {
    position: relative;
    width: 62em;
    height: 26em;
    border-radius: 99em;
    overflow: hidden;
    background: #7fb2dd;
    box-shadow: inset 0 1em 2.4em rgba(0, 0, 0, 0.26);
    transition: background 500ms ease, box-shadow 500ms ease;
  }

  /* 云：浅色浮在上半，深色整体下沉 */
  .clouds { position: absolute; inset: 0; transition: transform 500ms cubic-bezier(0.34, 1.3, 0.5, 1); }
  .clouds i { position: absolute; border-radius: 99em; background: rgba(255, 255, 255, 0.86); }
  .clouds i:nth-child(1) { left: 30em; top: 15em; width: 18em; height: 5em; }
  .clouds i:nth-child(2) { left: 40em; top: 11.5em; width: 12em; height: 5em; }
  .clouds i:nth-child(3) { left: 21em; top: 18em; width: 11em; height: 4.4em; opacity: 0.7; }

  /* 星：深色浮现 */
  .stars { position: absolute; inset: 0; opacity: 0; transition: opacity 450ms ease 120ms; }
  .stars i { position: absolute; width: 1.5em; height: 1.5em; border-radius: 50%; background: #fff; box-shadow: 0 0 0.8em rgba(255, 255, 255, 0.9); }
  .stars i:nth-child(1) { left: 8em; top: 7em; }
  .stars i:nth-child(2) { left: 16em; top: 4.5em; width: 1.1em; height: 1.1em; }
  .stars i:nth-child(3) { left: 24em; top: 9em; }
  .stars i:nth-child(4) { left: 13em; top: 15.5em; width: 1.1em; height: 1.1em; }
  .stars i:nth-child(5) { left: 30em; top: 6em; width: 1.2em; height: 1.2em; }

  /* 天体：浅色是太阳，深色右移成月亮 */
  .orb {
    position: absolute;
    top: 3em;
    left: 3em;
    width: 20em;
    height: 20em;
    border-radius: 50%;
    background: #ffc93c;
    box-shadow: 0 0 2.4em rgba(255, 201, 60, 0.6), inset -1em -1.2em 1.6em rgba(0, 0, 0, 0.14);
    transition:
      transform 480ms cubic-bezier(0.34, 1.3, 0.5, 1),
      background 480ms ease,
      box-shadow 480ms ease;
  }
  .craters { position: absolute; inset: 0; opacity: 0; transition: opacity 400ms ease 120ms; }
  .craters i { position: absolute; border-radius: 50%; background: rgba(0, 0, 0, 0.1); }
  .craters i:nth-child(1) { left: 4em; top: 4.5em; width: 5em; height: 5em; }
  .craters i:nth-child(2) { left: 11em; top: 9em; width: 3.4em; height: 3.4em; }
  .craters i:nth-child(3) { left: 6em; top: 12em; width: 2.6em; height: 2.6em; }

  :host([value="dark"]) .track {
    background: #1b2236;
    box-shadow: inset 0 1em 2.4em rgba(0, 0, 0, 0.5);
  }
  :host([value="dark"]) .clouds { transform: translateY(9em); }
  :host([value="dark"]) .stars { opacity: 1; }
  :host([value="dark"]) .orb {
    transform: translateX(36em);
    background: #e2e6ec;
    box-shadow: 0 0 2.2em rgba(226, 230, 236, 0.42), inset -1em -1.2em 1.6em rgba(0, 0, 0, 0.12);
  }
  :host([value="dark"]) .craters { opacity: 1; }

  @media (hover: hover) and (pointer: fine) {
    :host(:hover) .orb { transform: translateX(3em); }
    :host([value="dark"]:hover) .orb { transform: translateX(33em); }
    :host(:hover) .clouds { transform: translateY(-1.4em); }
    :host([value="dark"]:hover) .clouds { transform: translateY(7.6em); }
  }
  :host(:active) .orb { transform: translateX(1em) scale(0.94); }
  :host([value="dark"]:active) .orb { transform: translateX(35em) scale(0.94); }

  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { transition: none !important; animation: none !important; }
  }
</style>
<span class="track" aria-hidden="true">
  <span class="stars"><i></i><i></i><i></i><i></i><i></i></span>
  <span class="clouds"><i></i><i></i><i></i></span>
  <span class="orb"><span class="craters"><i></i><i></i><i></i></span></span>
</span>`;

function registerThemeToggle() {
  if (customElements.get("theme-toggle")) return;

  class ThemeToggle extends HTMLElement {
    static get observedAttributes() {
      return ["value", "size", "disabled"];
    }

    constructor() {
      super();
      const shadow = this.attachShadow({ mode: "open" });
      shadow.innerHTML = TOGGLE_TEMPLATE;
      this.addEventListener("click", (event) => {
        if (!this.disabled) this._activate(event);
      });
      this.addEventListener("keydown", (event) => {
        if (!["Enter", " ", "Spacebar"].includes(event.key)) return;
        event.preventDefault();
        if (!this.disabled && !event.repeat) this._activate(event);
      });
    }

    connectedCallback() {
      this.setAttribute("role", "switch");
      if (!this.hasAttribute("tabindex")) this.setAttribute("tabindex", "0");
      if (!this.hasAttribute("value")) {
        this.value = document.documentElement.getAttribute("data-theme");
      }
      this._render();
    }

    attributeChangedCallback() {
      this._render();
    }

    get value() {
      return normalizeTheme(this.getAttribute("value"));
    }

    set value(next) {
      this.setAttribute("value", normalizeTheme(next));
    }

    get size() {
      const value = Number(this.getAttribute("size"));
      return Number.isFinite(value) && value > 0 ? value : 1.1;
    }

    get disabled() {
      return this.hasAttribute("disabled");
    }

    _render() {
      if (!this.isConnected) return;
      this.style.fontSize = `${this.size}px`;
      this.setAttribute("aria-checked", String(this.value === THEME_DARK));
      this.setAttribute("aria-label", this.getAttribute("aria-label") || "切换深浅主题");
    }

    _activate(source) {
      const next = nextTheme(this.value);
      this.value = next;
      const rect = this.getBoundingClientRect();
      const point =
        source && source.type === "click" && source.detail > 0 && Number.isFinite(source.clientX)
          ? { x: source.clientX, y: source.clientY }
          : { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
      // 组件只负责上报意图，真正的主题下发由 initTheme 里的监听统一处理
      const event = new CustomEvent("change", {
        detail: next,
        bubbles: true,
        composed: true,
      });
      Object.defineProperty(event, "point", { value: point, enumerable: true });
      this.dispatchEvent(event);
    }
  }

  customElements.define("theme-toggle", ThemeToggle);
}

/** 启动：注册组件、应用首屏主题、绑定系统配色变化与点击切换 */
export function initTheme() {
  // 主题是增强能力，任何异常都不应中断调用方（app.js）的其余初始化
  try {
    registerThemeToggle();
  } catch (error) {
    console.error("主题开关注册失败，已降级为无开关模式", error);
  }

  const stored = readStoredTheme(window.localStorage);
  applyThemeDom(resolveInitialTheme(stored, prefersDarkScheme()));

  const media = window.matchMedia("(prefers-color-scheme: dark)");
  media.addEventListener("change", (event) => {
    // 仅当用户从未手动选择过时才跟随系统
    if (isStoredTheme(readStoredTheme(window.localStorage))) return;
    applyThemeDom(event.matches ? THEME_DARK : THEME_LIGHT);
  });

  document.querySelectorAll("theme-toggle").forEach((toggle) => {
    toggle.addEventListener("change", (event) => {
      setSiteTheme(event.detail, event.point || null);
    });
  });
}
