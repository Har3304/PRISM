import { useMemo, useRef, useState } from "react";
import { api, ApiError, download } from "../api";
import { Dialog, Field } from "../components/ui";
import { useApp } from "../state";
import { exportFile, importFile, resolveScheme } from "./apply";
import { Appearance, contrast, contrastPairs, PRESETS, tokens, validateAccent, variant } from "./tokens";

export function PresetGrid({ value, onPick }: { value: string; onPick: (id: Appearance["preset"]) => void }) {
  return (
    <div className="presets" role="radiogroup" aria-label="Theme preset">
      {PRESETS.map((p) => (
        <button key={p.id} role="radio" aria-checked={value === p.id} className={`preset ${value === p.id ? "on" : ""}`} onClick={() => onPick(p.id)} data-testid={`preset-${p.id}`} title={p.note}>
          <span className="swatches" aria-hidden="true">{[p.canvas, p.surface, p.ink, p.accent].map((c) => <i key={c} style={{ background: c }} />)}</span>
          {p.name}
        </button>
      ))}
    </div>
  );
}

/** Appearance studio: live preview (draft), apply, undo, reset, strict JSON import/export. */
export function Studio({ onClose }: { onClose: () => void }) {
  const { saved, savedSource, draft, setDraft, persist, toast, role, ws, refreshMe } = useApp();
  const cur = draft ?? saved;
  const set = (patch: Partial<Appearance>) => setDraft({ ...cur, ...patch });
  const [hex, setHex] = useState(cur.accent ?? "");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const scheme = resolveScheme(cur);

  const audit = useMemo(() => {
    const t = tokens(cur.preset, scheme, cur.contrast, cur.accent);
    const pairs = contrastPairs(t, cur.contrast === "high");
    const fails = pairs.filter(([fg, bg, , ratio]) => contrast(t[fg], t[bg]) < ratio);
    return { total: pairs.length, fails: fails.length, text: contrast(t["--ink"], t["--surface"]) };
  }, [cur, scheme]);

  function tryAccent(v: string) {
    setHex(v);
    if (!v) { set({ accent: null }); setMsg(null); return; }
    const r = validateAccent(v, cur.preset, scheme);
    setMsg({ ok: r.ok, text: r.message });
    if (r.ok) set({ accent: v.toLowerCase() });
  }
  async function save(a: Appearance | null, text: string) {
    try { await persist(a); toast(text, "ok"); } catch (e) { toast(e instanceof ApiError ? e.message : "Could not save.", "bad"); }
  }
  async function onImport(f: File | undefined) {
    if (!f) return;
    try { const a = importFile(await f.text()); setDraft(a); setHex(a.accent ?? ""); setMsg({ ok: true, text: "Imported as a preview. Apply to keep it." }); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    if (file.current) file.current.value = "";
  }
  async function asDefault() {
    try { await api(`/api/w/${ws!.id}/appearance`, { method: "PUT", body: cur }); await refreshMe(); toast("Saved as this workspace's default.", "ok"); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Could not save.", "bad"); }
  }
  const native = PRESETS.find((p) => p.id === cur.preset)!;
  const v = variant(native, scheme);

  return (
    <Dialog title="Appearance studio" onClose={onClose} side>
      <p className="muted small">Changes preview instantly and only for you. {draft ? <b>Previewing - not saved yet.</b> : <>Using your {savedSource === "personal" ? "saved choice" : savedSource === "workspace" ? "workspace default" : "product default"}.</>}</p>
      <PresetGrid value={cur.preset} onPick={(preset) => set({ preset })} />
      <p className="muted small">{native.name}: {native.note}. {native.native !== scheme && `Showing the derived ${scheme} variant (${v.canvas.toLowerCase()}).`}</p>
      <div className="studio-grid">
        <Field label="Mode"><Seg value={cur.scheme} options={["system", "light", "dark"]} on={(scheme) => set({ scheme: scheme as Appearance["scheme"] })} name="Mode" /></Field>
        <Field label="Contrast"><Seg value={cur.contrast} options={["normal", "high"]} on={(c) => set({ contrast: c as Appearance["contrast"] })} name="Contrast" /></Field>
        <Field label="Density"><Seg value={cur.density} options={["compact", "comfortable", "spacious"]} on={(d) => set({ density: d as Appearance["density"] })} name="Density" /></Field>
        <Field label="Motion"><Seg value={cur.motion} options={["system", "full", "reduced", "off"]} on={(m) => set({ motion: m as Appearance["motion"] })} name="Motion" /></Field>
        <Field label={`Text size (${Math.round(cur.font_scale * 100)}%)`}>
          <input type="range" min={0.85} max={1.4} step={0.05} value={cur.font_scale} onChange={(e) => set({ font_scale: Number(e.target.value) })} />
        </Field>
        <Field label="Custom accent" hint="Checked against every surface; adjusted if it would be hard to read.">
          <span className="accent-row">
            <input type="color" aria-label="Pick accent colour" value={/^#[0-9a-f]{6}$/i.test(hex) ? hex : tokens(cur.preset, scheme)["--accent"]} onChange={(e) => tryAccent(e.target.value)} />
            <input value={hex} onChange={(e) => tryAccent(e.target.value.trim())} placeholder="#7c5cff" maxLength={7} aria-label="Accent hex value" spellCheck={false} />
            <button className="btn ghost small" onClick={() => tryAccent("")}>Clear</button>
          </span>
        </Field>
      </div>
      {msg && <p className={msg.ok ? "note-ok" : "note-bad"} role="status">{msg.text}</p>}
      <p className="small" data-testid="contrast-audit">{audit.fails === 0 ? "✓" : "✕"} Contrast check: {audit.total - audit.fails} of {audit.total} colour pairs meet their ratio. Body text is {audit.text.toFixed(1)}:1.</p>
      <div className="studio-sample" aria-hidden="true">
        <span className="pill tone-ok">✓ approved</span> <span className="pill tone-warn">◷ pending</span> <span className="pill tone-bad">✕ invalid</span>
        <code>USD 25 / seat</code> <span className="passage add">+ added</span> <span className="passage del">− removed</span>
        <span className="series">{[1, 2, 3, 4, 5].map((i) => <i key={i} style={{ background: `var(--series-${i})` }} />)}</span>
      </div>
      <div className="studio-actions">
        <button className="btn primary" disabled={!draft} onClick={() => save(cur, "Appearance saved for you.")} data-testid="studio-apply">Apply</button>
        <button className="btn" disabled={!draft} onClick={() => { setDraft(null); setHex(saved.accent ?? ""); setMsg(null); }} data-testid="studio-undo">Undo preview</button>
        <button className="btn ghost" onClick={() => { setHex(""); setMsg(null); save(null, "Reset to the workspace default."); }} data-testid="studio-reset">Reset</button>
      </div>
      <div className="studio-actions">
        <button className="btn ghost small" onClick={() => download("prism-appearance.json", exportFile(cur), "application/json")}>Export JSON</button>
        <button className="btn ghost small" onClick={() => file.current?.click()}>Import JSON</button>
        <input ref={file} type="file" accept="application/json,.json" className="sr" aria-label="Import appearance file" data-testid="studio-import" onChange={(e) => onImport(e.target.files?.[0])} />
        {role === "admin" && <button className="btn ghost small" onClick={asDefault}>Save as workspace default</button>}
      </div>
    </Dialog>
  );
}

function Seg({ value, options, on, name }: { value: string; options: string[]; on: (v: string) => void; name: string }) {
  return (
    <span className="seg" role="radiogroup" aria-label={name}>
      {options.map((o) => <button key={o} role="radio" aria-checked={value === o} className={value === o ? "on" : ""} onClick={() => on(o)}>{o}</button>)}
    </span>
  );
}
