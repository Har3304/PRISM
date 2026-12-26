import { Appearance, DEFAULT_APPEARANCE, parseAppearance, Scheme, tokens } from "./tokens";

const CACHE = "prism.theme.cache";
const LOCAL = "prism.appearance";

export function systemScheme(): Scheme {
  return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
export function resolveScheme(a: Appearance): Scheme {
  return a.scheme === "system" ? systemScheme() : a.scheme;
}

/** Write tokens to :root. Only CSS variables and data attributes change, so React state is untouched. */
export function applyAppearance(a: Appearance, persistCache = true): void {
  const root = document.documentElement;
  const scheme = resolveScheme(a);
  const vars = tokens(a.preset, scheme, a.contrast, a.accent);
  for (const [k, v] of Object.entries(vars)) root.style.setProperty(k, v);
  root.dataset.preset = a.preset;
  root.dataset.scheme = scheme;
  root.dataset.density = a.density;
  root.dataset.motion = a.motion;
  root.dataset.contrast = a.contrast;
  root.style.colorScheme = scheme;
  root.style.fontSize = `${Math.round(16 * a.font_scale * 100) / 100}px`;
  if (persistCache) {
    try {
      localStorage.setItem(CACHE, JSON.stringify({
        v: 1, scheme: a.scheme, preset: a.preset, density: a.density, motion: a.motion, contrast: a.contrast,
        fs: Math.round(16 * a.font_scale * 100) / 100,
        light: tokens(a.preset, "light", a.contrast, a.accent), dark: tokens(a.preset, "dark", a.contrast, a.accent),
      }));
    } catch { /* storage unavailable: the theme still applies for this page view */ }
  }
}

export function loadLocal(): Appearance | null {
  try {
    const raw = localStorage.getItem(LOCAL);
    return raw ? parseAppearance(JSON.parse(raw)) : null;
  } catch {
    return null;
  }
}
export function saveLocal(a: Appearance | null): void {
  try {
    if (a) localStorage.setItem(LOCAL, JSON.stringify(a));
    else localStorage.removeItem(LOCAL);
  } catch { /* ignore */ }
}

/** Personal choice wins over the workspace default, which wins over the product default (Orchid). */
export function effective(personal: unknown, workspace: unknown): { value: Appearance; source: "personal" | "workspace" | "default" } {
  for (const [candidate, source] of [[personal, "personal"], [workspace, "workspace"]] as const) {
    if (candidate) {
      try { return { value: parseAppearance(candidate), source }; } catch { /* fall through to the next level */ }
    }
  }
  return { value: DEFAULT_APPEARANCE, source: "default" };
}

export function exportFile(a: Appearance): string {
  return JSON.stringify({ format: "prism.appearance", ...a }, null, 2);
}
export function importFile(text: string): Appearance {
  if (text.length > 4000) throw new Error("File is too large to be an appearance file.");
  let data: unknown;
  try { data = JSON.parse(text); } catch { throw new Error("This is not a JSON file."); }
  if (typeof data !== "object" || data === null || (data as Record<string, unknown>).format !== "prism.appearance") {
    throw new Error('Not a PRISM appearance file (missing "format": "prism.appearance").');
  }
  const { format: _format, ...rest } = data as Record<string, unknown>;
  return parseAppearance(rest);
}
