/** Dark (default, the reference design) / light / system theme, remembered in this browser. */

export type Theme = "system" | "light" | "dark";
const KEY = "carborewind.theme";

export function savedTheme(): Theme {
  try {
    const value = localStorage.getItem(KEY);
    if (value === "light" || value === "dark" || value === "system")
      return value;
  } catch {
    /* storage unavailable: the default */
  }
  return "dark";
}

export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
}

export function setTheme(theme: Theme): void {
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    /* not remembered, applied all the same */
  }
  applyTheme(theme);
}
