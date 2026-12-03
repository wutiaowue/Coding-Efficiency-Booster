const STORAGE_KEY = "ca-theme";
const media = window.matchMedia("(prefers-color-scheme: light)");

export function getThemePreference() {
  return localStorage.getItem(STORAGE_KEY) || "system";
}

function applyTheme(preference) {
  const resolved =
    preference === "system" ? (media.matches ? "light" : "dark") : preference;
  document.documentElement.dataset.theme = resolved;
  document.querySelectorAll("#themeSwitch button").forEach((button) => {
    button.classList.toggle("active", button.dataset.themeValue === preference);
  });
}

export function initTheme() {
  applyTheme(getThemePreference());
  media.addEventListener("change", () => {
    if (getThemePreference() === "system") applyTheme("system");
  });
  document.getElementById("themeSwitch").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-theme-value]");
    if (!button) return;
    localStorage.setItem(STORAGE_KEY, button.dataset.themeValue);
    applyTheme(button.dataset.themeValue);
  });
}
