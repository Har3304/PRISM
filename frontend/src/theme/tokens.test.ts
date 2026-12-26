import { describe, expect, it } from "vitest";
import { contrast, contrastPairs, DEFAULT_APPEARANCE, parseAppearance, PRESETS, tokens, validateAccent, variant } from "./tokens";

const SCHEMES = ["light", "dark"] as const;
const MODES = ["normal", "high"] as const;
const CUSTOM = [null, "#ff0000", "#ffff00", "#00ff00", "#0000ff", "#777777", "#ffffff", "#000000", "#ff69b4"];

describe("token contrast", () => {
  let checked = 0;
  for (const p of PRESETS) for (const scheme of SCHEMES) for (const mode of MODES) {
    it(`${p.name} / ${scheme} / ${mode} contrast: every pair meets its ratio`, () => {
      for (const accent of CUSTOM) {
        const t = tokens(p.id, scheme, mode, accent);
        for (const [fg, bg, label, ratio] of contrastPairs(t, mode === "high")) {
          const r = contrast(t[fg], t[bg]);
          checked++;
          expect(r, `${label} with accent ${accent}: ${t[fg]} on ${t[bg]} = ${r.toFixed(2)}`).toBeGreaterThanOrEqual(ratio);
        }
      }
    });
  }
  it("covers 6 presets x 2 schemes x 2 contrast modes", () => {
    expect(PRESETS.length * SCHEMES.length * MODES.length).toBe(24);
    expect(checked).toBeGreaterThan(5000);
  });
});

describe("variants", () => {
  it("keeps the specified swatches for each preset's native scheme", () => {
    const orchid = PRESETS.find((p) => p.id === "orchid")!;
    expect(variant(orchid, "dark")).toEqual({ canvas: "#211633", surface: "#32244A", ink: "#FCF6FF", accent: "#E4B6FF" });
    const t = tokens("orchid", "dark");
    expect(t["--bg"]).toBe("#211633"); expect(t["--surface"]).toBe("#32244a"); expect(t["--accent"]).toBe("#e4b6ff");
    expect(tokens("porcelain", "light")["--accent"]).toBe("#2949b5");
    expect(tokens("field-notes", "light")["--ink"]).toBe("#16392e");
  });
  it("derives an opposite variant that really is the other scheme", () => {
    for (const p of PRESETS) {
      const light = tokens(p.id, "light"), dark = tokens(p.id, "dark");
      expect(contrast(light["--bg"], "#000000")).toBeGreaterThan(contrast(light["--bg"], "#ffffff"));
      expect(contrast(dark["--bg"], "#ffffff")).toBeGreaterThan(contrast(dark["--bg"], "#000000"));
    }
  });
});

describe("custom accent", () => {
  it("rejects anything that is not a hex colour", () => {
    for (const bad of ["red", "#fff", "#12345g", "url(x)", "#fff;background:red", ""]) expect(validateAccent(bad, "orchid", "dark").ok).toBe(false);
  });
  it("adjusts a low-contrast accent instead of applying it", () => {
    const r = validateAccent("#3a2a55", "orchid", "dark");
    expect(r.ok).toBe(true); expect(r.adjusted).toBe(true);
    expect(contrast(r.value!, "#32244a")).toBeGreaterThanOrEqual(4.5);
    expect(validateAccent("#e4b6ff", "orchid", "dark").adjusted).toBe(false);
  });
});

describe("appearance import", () => {
  it("accepts a valid file and fills defaults", () => {
    expect(parseAppearance({ version: 1, preset: "blueprint", accent: "#AABBCC" })).toEqual({ ...DEFAULT_APPEARANCE, preset: "blueprint", accent: "#aabbcc" });
  });
  it("rejects unknown keys, wrong versions and out-of-range values", () => {
    const bad: unknown[] = [null, [], "x", { version: 2 }, { version: 1, preset: "nope" }, { version: 1, css: "x" }, { version: 1, font_scale: 3 },
      { version: 1, accent: "javascript:alert(1)" }, { version: 1, motion: 1 }, { version: 1, __proto__: { polluted: true }, extra: 1 }];
    for (const b of bad) expect(() => parseAppearance(b)).toThrow();
  });
});
