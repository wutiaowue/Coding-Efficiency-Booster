/** 侧边栏宽度约束与持久化键（纯函数，便于单测）。 */

export const SIDEBAR_MIN_WIDTH = 240;
export const SIDEBAR_MAX_WIDTH = 520;
export const SIDEBAR_DEFAULT_WIDTH = 300;
export const SIDEBAR_STORAGE_KEY = "ca-sidebar-width";

/**
 * 约束侧边栏宽度：最小 240，最大 520，且不超过视口宽度的一半。
 * @param {number|string} value 期望宽度
 * @param {number} viewportWidth 视口宽度；0 表示不做视口限制
 */
export function clampSidebarWidth(value, viewportWidth = 0) {
  const numeric = Number(value);
  const base =
    Number.isFinite(numeric) && numeric > 0 ? numeric : SIDEBAR_DEFAULT_WIDTH;
  let max = SIDEBAR_MAX_WIDTH;
  if (viewportWidth > 0) {
    max = Math.min(
      SIDEBAR_MAX_WIDTH,
      Math.max(SIDEBAR_MIN_WIDTH, Math.round(viewportWidth * 0.5)),
    );
  }
  return Math.min(Math.max(Math.round(base), SIDEBAR_MIN_WIDTH), max);
}
