// Semantic design tokens. Six presets, each with a light and a dark variant derived from four swatches
// (canvas, surface, primary text, accent). Every text token is pushed to the WCAG contrast it needs,
// so a preset, a variant or a custom accent can never produce unreadable text. Tested in tokens.test.ts.

export type Scheme = "light" | "dark";
export type PresetId = "neural-nexus" | "porcelain" | "blueprint" | "copper-atelier" | "orchid" | "field-notes";

export interface Appearance {
  version: 1;
  preset: PresetId;
  scheme: "system" | Scheme;
  contrast: "normal" | "high";
  density: "compact" | "comfortable" | "spacious";
  motion: "system" | "full" | "reduced" | "off";
  font_scale: number;
  accent: string | null;
}

export const DEFAULT_APPEARANCE: Appearance = {
  version: 1, preset: "orchid", scheme: "dark", contrast: "normal", density: "comfortable", motion: "system", font_scale: 1, accent: null,
};

interface Preset {
  id: PresetId; name: string; native: Scheme; canvas: string; surface: string; ink: string; accent: string;
  radius: string; display: string; body: string; note: string; texture: "dots" | "none" | "grid" | "rules" | "halo" | "contour";
}

const SANS = "Inter, 'Segoe UI', system-ui, -apple-system, 'Helvetica Neue', Arial, sans-serif";
const GEO = "'Avenir Next', Avenir, 'Century Gothic', 'Segoe UI', system-ui, sans-serif";
const SERIF = "'Iowan Old Style', 'Palatino Linotype', Palatino, Georgia, 'Times New Roman', serif";
const MONO = "ui-monospace, 'SF Mono', 'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace";

export const PRESETS: Preset[] = [
  { id: "neural-nexus", name: "Neural Nexus", native: "dark", canvas: "#0B1120", surface: "#151F35", ink: "#EEF4FF", accent: "#81E6D9", radius: "10px", display: GEO, body: GEO, texture: "dots", note: "Ink navy, luminous paths, geometric sans" },
  { id: "porcelain", name: "Porcelain", native: "light", canvas: "#F4F5F8", surface: "#FFFFFF", ink: "#19273A", accent: "#2949B5", radius: "12px", display: SERIF, body: SANS, texture: "none", note: "White planes, cobalt rules, editorial headings" },
  { id: "blueprint", name: "Blueprint", native: "dark", canvas: "#062B46", surface: "#103B59", ink: "#F2FAFF", accent: "#80DEFF", radius: "0px", display: MONO, body: SANS, texture: "grid", note: "Technical grid, square corners, tabular labels" },
  { id: "copper-atelier", name: "Copper Atelier", native: "light", canvas: "#F8F0E5", surface: "#FFFBF5", ink: "#36241B", accent: "#993D18", radius: "4px", display: SERIF, body: SERIF, texture: "rules", note: "Warm paper, serif titles, copper annotations" },
  { id: "orchid", name: "Orchid", native: "dark", canvas: "#211633", surface: "#32244A", ink: "#FCF6FF", accent: "#E4B6FF", radius: "18px", display: SANS, body: SANS, texture: "halo", note: "Plum surfaces, violet focus halos, rounded inspectors" },
  { id: "field-notes", name: "Field Notes", native: "light", canvas: "#EAF2EB", surface: "#FAFFFA", ink: "#16392E", accent: "#086149", radius: "8px", display: SANS, body: SANS, texture: "contour", note: "Sage canvas, forest ink, compact field labels" },
];

// ---------------------------------------------------------------- colour maths
export function parseHex(hex: string): [number, number, number] {
  const m = /^#([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) throw new Error(`not a #RRGGBB colour: ${hex}`);
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
const toHex = (rgb: number[]) => "#" + rgb.map((c) => Math.round(Math.min(255, Math.max(0, c))).toString(16).padStart(2, "0")).join("");

export function luminance(hex: string): number {
  const [r, g, b] = parseHex(hex).map((c) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
export function mix(a: string, b: string, weightA: number): string {
  const [x, y] = [parseHex(a), parseHex(b)];
  return toHex(x.map((c, i) => c * weightA + y[i] * (1 - weightA)));
}
function toHsl(hex: string): [number, number, number] {
  const [r, g, b] = parseHex(hex).map((c) => c / 255);
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
  if (!d) return [0, 0, l];
  const s = d / (1 - Math.abs(2 * l - 1));
  const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [(h * 60 + 360) % 360, s, l];
}
function hsl(h: number, s: number, l: number): string {
  const c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs(((h / 60) % 2) - 1)), m = l - c / 2;
  const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return toHex([r, g, b].map((v) => (v + m) * 255));
}
/** Move `fg` towards black or white (whichever helps) until it reaches `ratio` against every background. */
export function ensure(fg: string, backgrounds: string[], ratio: number): string {
  const ok = (c: string) => backgrounds.every((bg) => contrast(c, bg) >= ratio);
  if (ok(fg)) return fg.toLowerCase();
  const darkBg = backgrounds.reduce((s, bg) => s + luminance(bg), 0) / backgrounds.length < 0.4;
  const target = darkBg ? "#ffffff" : "#000000";
  for (let i = 1; i <= 50; i++) {
    const c = mix(target, fg, i / 50);
    if (ok(c)) return c;
  }
  return target;
}

// ---------------------------------------------------------------- variants
interface Base { canvas: string; surface: string; ink: string; accent: string }

export function variant(p: Preset, scheme: Scheme): Base {
  if (p.native === scheme) return { canvas: p.canvas, surface: p.surface, ink: p.ink, accent: p.accent };
  const [ah, as] = toHsl(p.accent);
  if (scheme === "light") { // dark preset -> light variant: keep the hue family, flip the lightness
    const [h, s] = toHsl(p.canvas);
    return { canvas: hsl(h, Math.min(s, 0.32), 0.955), surface: hsl(h, Math.min(s, 0.4), 0.995), ink: hsl(h, Math.min(s, 0.5), 0.14), accent: hsl(ah, Math.max(as * 0.75, 0.5), 0.34) };
  }
  const [h, s] = toHsl(p.ink);
  return { canvas: hsl(h, Math.min(s, 0.42), 0.085), surface: hsl(h, Math.min(s, 0.36), 0.14), ink: hsl(h, Math.min(s, 0.3), 0.95), accent: hsl(ah, Math.min(Math.max(as, 0.5), 0.85), 0.74) };
}

export type Tokens = Record<string, string>;

export function tokens(preset: PresetId, scheme: Scheme, contrastMode: "normal" | "high" = "normal", customAccent: string | null = null): Tokens {
  const p = PRESETS.find((x) => x.id === preset) ?? PRESETS[4];
  const base = variant(p, scheme);
  const high = contrastMode === "high";
  const text = high ? 7 : 4.5;
  let { canvas, surface } = base;
  if (high) { canvas = scheme === "dark" ? mix("#000000", canvas, 0.55) : mix("#ffffff", canvas, 0.6); surface = scheme === "dark" ? mix("#000000", surface, 0.45) : "#ffffff"; }
  const ink = ensure(high ? (scheme === "dark" ? "#ffffff" : "#000000") : base.ink, [canvas, surface], high ? 12 : 7);
  const rawAccent = customAccent ?? base.accent;
  const wash = mix(rawAccent, surface, high ? 0.14 : 0.1);
  const accent = ensure(rawAccent, [canvas, surface, wash], text); // accent used as text / icons / rules
  const muted = ensure(mix(ink, surface, high ? 0.9 : 0.72), [canvas, surface, wash], text);
  const onAccent = contrast("#000000", accent) >= contrast("#ffffff", accent) ? "#000000" : "#ffffff";
  const status = scheme === "dark"
    ? { ok: "#7ee2a8", warn: "#f3c969", bad: "#ff9d9d" }
    : { ok: "#0b6b3a", warn: "#8a5800", bad: "#a8262c" };
  const washes = { ok: mix(status.ok, surface, 0.12), warn: mix(status.warn, surface, 0.14), bad: mix(status.bad, surface, 0.12),
    add: mix(status.ok, surface, 0.16), del: mix(status.bad, surface, 0.16) };
  const st = (c: string, ...own: string[]) => ensure(c, [canvas, surface, wash, ...own], text);
  const [ah] = toHsl(accent);
  const series = [0, 150, 210, 55, 300].map((d) => ensure(hsl((ah + d) % 360, 0.62, scheme === "dark" ? 0.68 : 0.4), [surface, canvas], 3));
  const t: Tokens = {
    "--bg": canvas.toLowerCase(), "--surface": surface.toLowerCase(), "--ink": ink, "--accent": accent, "--muted": muted, "--wash": wash,
    "--on-accent": onAccent, "--line": mix(ink, surface, high ? 0.5 : 0.17), "--line-strong": ensure(mix(ink, surface, high ? 0.75 : 0.34), [surface, canvas], 3),
    "--raised": mix(ink, surface, 0.045), "--code-bg": mix(ink, surface, 0.07), "--overlay": scheme === "dark" ? "#000000" : mix(ink, "#000000", 0.6),
    "--ok": st(status.ok, washes.ok, washes.add), "--warn": st(status.warn, washes.warn), "--bad": st(status.bad, washes.bad, washes.del),
    "--ok-wash": washes.ok, "--warn-wash": washes.warn, "--bad-wash": washes.bad, "--add-bg": washes.add, "--del-bg": washes.del,
    "--focus": accent, "--radius": p.radius, "--font-display": p.display, "--font-body": p.body, "--font-mono": MONO,
  };
  series.forEach((c, i) => (t[`--series-${i + 1}`] = c));
  return t;
}

export const CHART_DASHES = ["none", "6 4", "2 4", "10 3 2 3", "1 5"]; // second, non-colour cue for every series

/** Pairs that must meet a ratio, with the ratio each needs. Used by the UI validator and by the automated test. */
export function contrastPairs(t: Tokens, high = false): Array<[string, string, string, number]> {
  const text = high ? 7 : 4.5;
  const out: Array<[string, string, string, number]> = [];
  for (const bg of ["--bg", "--surface", "--wash"]) for (const fg of ["--ink", "--muted", "--accent", "--ok", "--warn", "--bad"]) out.push([fg, bg, `${fg} on ${bg}`, text]);
  out.push(["--on-accent", "--accent", "text on accent", 4.5]);
  for (const fg of ["--ink", "--ok"]) out.push([fg, "--add-bg", `${fg} on --add-bg`, 4.5]);
  for (const fg of ["--ink", "--bad"]) out.push([fg, "--del-bg", `${fg} on --del-bg`, 4.5]);
  for (const bg of ["--ok-wash", "--warn-wash", "--bad-wash", "--raised", "--code-bg"]) out.push(["--ink", bg, `--ink on ${bg}`, 4.5]);
  out.push(["--ok", "--ok-wash", "--ok on its wash", 4.5], ["--warn", "--warn-wash", "--warn on its wash", 4.5], ["--bad", "--bad-wash", "--bad on its wash", 4.5]);
  for (let i = 1; i <= 5; i++) out.push([`--series-${i}`, "--surface", `chart series ${i}`, 3]);
  out.push(["--line-strong", "--surface", "control border", 3]);
  return out.filter(([fg, bg]) => t[fg] && t[bg]);
}

export function validateAccent(hex: string, preset: PresetId, scheme: Scheme): { ok: boolean; value?: string; adjusted?: boolean; message: string } {
  if (!/^#[0-9a-f]{6}$/i.test(hex)) return { ok: false, message: "Use a six-digit hex colour such as #7c5cff." };
  const value = tokens(preset, scheme, "normal", hex)["--accent"];
  const adjusted = value.toLowerCase() !== hex.toLowerCase();
  return { ok: true, value, adjusted, message: adjusted ? `Adjusted to ${value} so text in this colour stays readable (4.5:1).` : "Meets 4.5:1 on every surface." };
}

// ---------------------------------------------------------------- strict import / export
const ENUMS: Record<string, readonly string[]> = {
  preset: PRESETS.map((p) => p.id), scheme: ["system", "light", "dark"], contrast: ["normal", "high"],
  density: ["compact", "comfortable", "spacious"], motion: ["system", "full", "reduced", "off"],
};

export function parseAppearance(input: unknown): Appearance {
  if (typeof input !== "object" || input === null || Array.isArray(input)) throw new Error("Expected a JSON object.");
  const o = input as Record<string, unknown>;
  const allowed = new Set(["version", "preset", "scheme", "contrast", "density", "motion", "font_scale", "accent"]);
  for (const k of Object.keys(o)) if (!allowed.has(k)) throw new Error(`Unknown setting "${k.slice(0, 30)}".`);
  if (o.version !== 1) throw new Error("Unsupported version: this app reads appearance version 1.");
  const out: Appearance = { ...DEFAULT_APPEARANCE };
  for (const k of Object.keys(ENUMS)) {
    if (o[k] === undefined) continue;
    if (typeof o[k] !== "string" || !ENUMS[k].includes(o[k] as string)) throw new Error(`"${k}" must be one of: ${ENUMS[k].join(", ")}.`);
    (out as unknown as Record<string, unknown>)[k] = o[k];
  }
  if (o.font_scale !== undefined) {
    if (typeof o.font_scale !== "number" || !(o.font_scale >= 0.85 && o.font_scale <= 1.4)) throw new Error('"font_scale" must be a number from 0.85 to 1.4.');
    out.font_scale = o.font_scale;
  }
  if (o.accent !== undefined && o.accent !== null) {
    if (typeof o.accent !== "string" || !/^#[0-9a-f]{6}$/i.test(o.accent)) throw new Error('"accent" must be a #RRGGBB colour or null.');
    out.accent = o.accent.toLowerCase();
  }
  return out;
}
