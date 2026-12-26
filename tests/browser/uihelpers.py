"""Helpers for the browser tests (kept out of conftest so they can be imported by name)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs" / "screenshots"
CASE = json.loads((ROOT / "spec" / "ACCEPTANCE_CASE.json").read_text(encoding="utf-8"))
PRESETS = ["neural-nexus", "porcelain", "blueprint", "copper-atelier", "orchid", "field-notes"]


def open_demo(pg, run: bool = True):
    pg.goto("/")
    pg.get_by_test_id("open-demo").click()
    pg.wait_for_selector(".runbar")
    if run:
        pg.get_by_test_id("run-all").click()
        pg.wait_for_selector("[data-testid=change-material]")
        pg.wait_for_function("document.querySelector('[data-testid=kpi-exposure]')?.textContent.includes('$')")


def kpis(pg) -> dict:
    return {k: pg.get_by_test_id(f"kpi-{k}").inner_text() for k in ("growth", "deals", "exposure")}


def set_theme(pg, preset: str, scheme: str | None = None):
    """Switch theme through the app's own quick selector / studio (not by poking CSS)."""
    pg.get_by_test_id("theme-select").select_option(preset)
    if scheme:
        pg.get_by_test_id("open-studio").click()
        pg.get_by_role("radiogroup", name="Mode").get_by_role("radio", name=scheme).click()
        pg.get_by_test_id("studio-apply").click()
        pg.keyboard.press("Escape")
    pg.wait_for_function(f"document.documentElement.dataset.preset === '{preset}'")


CONTRAST_JS = """
() => {
  const lum = (c) => { const [r,g,b] = c.map(v => { v/=255; return v<=0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); }); return 0.2126*r+0.7152*g+0.0722*b; };
  const parse = (s) => { const m = s.match(/rgba?\\(([^)]+)\\)/); if (!m) return null; const p = m[1].split(',').map(Number); return {rgb: p.slice(0,3), a: p.length>3 ? p[3] : 1}; };
  const bgOf = (el) => { let stack = []; for (let n = el; n; n = n.parentElement) { const c = parse(getComputedStyle(n).backgroundColor); if (c && c.a > 0) { stack.push(c); if (c.a >= 1) break; } }
    let base = [255,255,255]; for (const c of stack.reverse()) base = base.map((v,i) => c.rgb[i]*c.a + v*(1-c.a)); return base; };
  const out = []; const seen = new Set();
  for (const el of document.querySelectorAll('main *, header *, .dialog *')) {
    if (!el.childNodes.length || ![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1)) continue;
    const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
    const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) < 0.9) continue;
    if (el.closest('[disabled], .sr, svg, .swatches, option, input[type=color]')) continue;
    const fg = parse(cs.color); if (!fg) continue; const bg = bgOf(el);
    const f = fg.rgb.map((v,i) => v*fg.a + bg[i]*(1-fg.a));
    const [hi, lo] = [lum(f), lum(bg)].sort((a,b) => b-a); const ratio = (hi+0.05)/(lo+0.05);
    const key = cs.color + '|' + bg.map(Math.round).join(',');
    if (seen.has(key)) continue; seen.add(key);
    out.push({ratio: Math.round(ratio*100)/100, text: el.textContent.trim().slice(0,30), cls: el.className.toString().slice(0,30), color: cs.color, bg: bg.map(Math.round).join(',')});
  }
  return out;
}
"""
