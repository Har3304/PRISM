import { useState } from "react";
import { api, ApiError, money, when } from "../api";
import { canEdit, PageHead, useAct } from "../components/common";
import { Dialog, Empty, Field, Loading, Panel, Pill, Problem } from "../components/ui";
import { useApp, useData } from "../state";

const MAX_BYTES = 1024 * 1024;
async function readFile(f: File): Promise<string> {
  if (f.size > MAX_BYTES) throw new Error(`"${f.name}" is ${(f.size / 1024).toFixed(0)} KB; the limit is 1024 KB.`);
  return f.text();
}

export function Sources() {
  const { ws, role, toast } = useApp();
  const base = `/api/w/${ws!.id}`;
  const sources = useData<any[]>(`${base}/sources`);
  const [open, setOpen] = useState<string | null>(null);
  const sid = open ?? sources.data?.[0]?.id ?? null;
  const src = useData<any>(sid ? `${base}/sources/${sid}` : null);
  const deals = useData<any[]>(`${base}/deals`);
  const imports = useData<any[]>(`${base}/imports`);
  const { act, busy } = useAct();
  const editor = canEdit(role);
  const [add, setAdd] = useState(false);
  const [form, setForm] = useState({ competitor: "", name: "", url: "", region: "global" });
  const [cap, setCap] = useState({ content: "", content_type: "text", effective_date: "" });
  const [pv, setPv] = useState<any | null>(null);
  const [batch, setBatch] = useState<any | null>(null);
  const [fix, setFix] = useState<{ f: any; amount: string } | null>(null);
  const [retract, setRetract] = useState("");
  const fail = (e: unknown) => toast(e instanceof ApiError || e instanceof Error ? e.message : "Failed", "bad");

  const create = () => act("create", async () => {
    const s = await api<any>(`${base}/sources`, { body: { competitor: form.competitor, name: form.name, region: form.region || "global", url: form.url || null, kind: form.url ? "feed" : "snapshot" } });
    setAdd(false); setOpen(s.id);
  }, "Source added.");
  const body = () => ({ content: cap.content, content_type: cap.content_type, effective_date: cap.effective_date || null });
  const preview = () => act("pv", async () => setPv(await api(`${base}/sources/${sid}/documents/preview`, { body: body() })));
  const stage = () => act("stage", async () => { const r = await api<any>(`${base}/sources/${sid}/documents`, { body: body() }); setPv(null); setCap({ ...cap, content: "" }); return r; },
    (r: any) => r.status === "duplicate" ? "Identical to the previous capture: stored, not processed." : "Capture staged. Run the analysis from Market signals or below.");
  const run = () => act("run", () => api(`${base}/runs`, { body: { source_id: sid, wait: true } }), (r: any) => `Analysis ${r.status}: ${r.result?.material_changes ?? 0} material, ${r.result?.cosmetic_changes ?? 0} cosmetic change(s).`);
  const onCapFile = async (f?: File) => { if (!f) return; try { setCap({ ...cap, content: await readFile(f), content_type: /\.html?$/i.test(f.name) ? "html" : "text" }); setPv(null); } catch (e) { fail(e); } };
  const onDeals = async (f?: File) => { if (!f) return; try { setBatch(await api(`${base}/imports/deals/preview`, { body: { filename: f.name, content: await readFile(f) } })); } catch (e) { fail(e); } };
  const s = src.data;

  return (
    <>
      <PageHead title="Sources and imports">{editor && <button className="btn primary" onClick={() => setAdd(true)}>Add source</button>}</PageHead>
      {sources.error && <Problem error={sources.error} retry={sources.reload} stale={sources.stale} />}
      <div className="layout">
        <div className="stack">
          <Panel title="Competitor sources">
            {!sources.data ? <Loading /> : sources.data.length === 0 ? <Empty title="No sources yet">Add a competitor pricing page or a notes source, then upload two captures to see what changed between them.</Empty> : (
              <ul className="rows pick">{sources.data.map((x) => (
                <li key={x.id}><button className={`row-btn ${x.id === sid ? "on" : ""}`} onClick={() => { setOpen(x.id); setPv(null); }}>
                  <span><b>{x.name}</b><small>{x.competitor} · {x.region}{x.staged ? ` · ${x.staged} staged` : ""}</small></span><Pill status={x.status} /></button></li>))}</ul>
            )}
          </Panel>
          {s && (
            <Panel title={s.name} aside={<Pill status={s.status} />}>
              {s.status === "retracted" && <p className="banner bad"><Pill status="retracted" /> Retracted {when(s.retracted_at)}: {s.retract_reason}. Its facts are not used as evidence.
                {editor && <button className="btn small" onClick={() => act("restore", () => api(`${base}/sources/${s.id}/restore`, { method: "POST" }), "Source restored and rebuilt from its original captures.")}>Restore</button>}</p>}
              <p className="muted small">{s.license_note || "No licence note."} {s.url ? `URL: ${s.url}` : "Captures are uploaded by hand."} Derived generation {s.generation} of {s.max_generation}.</p>
              <h3 className="h-small">Captures (originals are stored unchanged)</h3>
              {s.documents.length === 0 ? <Empty title="No captures yet">Paste or upload the page text below.</Empty> : (
                <div className="table-wrap"><table><thead><tr><th>Version</th><th>Effective</th><th>Origin</th><th>Status</th><th>Not parsed</th></tr></thead>
                  <tbody>{s.documents.map((x: any) => <tr key={x.id}><td>v{x.version}</td><td>{x.effective_date}</td><td>{x.origin}</td><td><Pill status={x.status} /></td>
                    <td>{x.rejected.length ? <details><summary>{x.rejected.length} mention(s)</summary><ul>{x.rejected.map((r: any, i: number) => <li key={i}>“{r.text}” - {r.reason}</li>)}</ul></details> : "–"}</td></tr>)}</tbody></table></div>
              )}
              <h3 className="h-small">Pricing facts</h3>
              {s.facts.length === 0 ? <p className="muted">No facts extracted yet.</p> : (
                <div className="table-wrap"><table><thead><tr><th>Plan</th><th className="num">Price</th><th>Valid</th><th>Kind</th><th>Status</th>{editor && <th><span className="sr">Actions</span></th>}</tr></thead>
                  <tbody>{s.facts.map((f: any) => <tr key={f.id}><td>{f.plan}</td><td className="num">{money(f.currency, f.amount)} / {f.billing_unit} / {f.billing_period}</td><td>{f.valid_from} → {f.valid_to ?? "now"}</td>
                    <td>{f.kind === "human_correction" ? "Human correction" : "Observed"}</td><td><Pill status={f.status} /></td>
                    {editor && <td className="actions">{f.status === "active" && f.kind === "observed" && <button className="btn ghost small" onClick={() => setFix({ f, amount: f.amount })}>Correct</button>}
                      {f.status === "active" && f.kind === "human_correction" && <button className="btn ghost small" onClick={() => act("rev", () => api(`${base}/facts/${f.id}/revert`, { method: "POST" }), "Correction undone; the observed value is back.")}>Undo correction</button>}</td>}</tr>)}</tbody></table></div>
              )}
              {editor && s.status === "active" && (
                <>
                  <h3 className="h-small">Add a capture</h3>
                  <div className="form-grid">
                    <Field label="Page text or HTML" hint="Paste, or choose a file up to 1 MB. Nothing is stored until you stage it.">
                      <textarea rows={5} value={cap.content} onChange={(e) => { setCap({ ...cap, content: e.target.value }); setPv(null); }} placeholder={"Team: $25 per seat per month"} /></Field>
                    <div className="stack tight">
                      <Field label="File"><input type="file" accept=".html,.htm,.txt,.md,text/*" onChange={(e) => onCapFile(e.target.files?.[0])} /></Field>
                      <Field label="Format"><select value={cap.content_type} onChange={(e) => setCap({ ...cap, content_type: e.target.value })}><option value="text">Plain text / notes</option><option value="html">HTML page</option></select></Field>
                      <Field label="Effective date"><input type="date" value={cap.effective_date} onChange={(e) => setCap({ ...cap, effective_date: e.target.value })} /></Field>
                    </div>
                  </div>
                  <p className="row-actions">
                    <button className="btn" onClick={preview} disabled={!cap.content.trim() || !!busy}>Preview</button>
                    <button className="btn primary" onClick={stage} disabled={!cap.content.trim() || !!busy}>Stage capture</button>
                    <button className="btn" onClick={run} disabled={!s.staged || !!busy}>Analyse {s.staged || ""} staged</button>
                    {s.url && <button className="btn ghost" onClick={() => act("fetch", () => api(`${base}/sources/${s.id}/fetch`, { method: "POST" }), "Fetched and staged.")} disabled={!!busy}>Fetch now</button>}
                  </p>
                  {pv && <div className="preview-box"><span className="eyebrow">Preview - nothing stored</span>
                    <p>{pv.passages.length} passages, {pv.noise_passages} tagged as navigation noise. {pv.facts.length} pricing fact(s): {pv.facts.map((f: any) => `${f.plan} ${f.currency} ${f.amount}/${f.billing_unit}/${f.billing_period}`).join("; ") || "none"}.</p>
                    {pv.rejected.length > 0 && <ul>{pv.rejected.map((r: any, i: number) => <li key={i}><Pill status="warn" label="not parsed" /> “{r.text}” - {r.reason}</li>)}</ul>}</div>}
                  <details className="danger"><summary>Retract or reprocess this source</summary>
                    <Field label="Reason for retraction" hint="Retracting withdraws every card, briefing and pending approval built on this source."><input value={retract} onChange={(e) => setRetract(e.target.value)} maxLength={300} /></Field>
                    <p className="row-actions"><button className="btn danger-btn" disabled={retract.trim().length < 3 || !!busy} data-testid="retract"
                      onClick={() => act("retract", () => api<any>(`${base}/sources/${s.id}/retract`, { body: { reason: retract } }), (r) => `Source retracted. Withdrawn: ${r.invalidated.cards} card(s), ${r.invalidated.exposures} exposure result(s).`)}>Retract source</button>
                      <button className="btn ghost" disabled={!!busy} onClick={() => act("re", () => api(`${base}/sources/${s.id}/reprocess`, { method: "POST" }), "Rebuilt from the original captures as a new generation.")}>Reprocess from originals</button>
                      {s.max_generation > 1 && s.generation > 1 && <button className="btn ghost" disabled={!!busy} onClick={() => act("gen", () => api(`${base}/sources/${s.id}/generation`, { body: { generation: s.generation - 1 } }), "Switched back to the previous generation.")}>Revert to generation {s.generation - 1}</button>}</p>
                  </details>
                </>
              )}
            </Panel>
          )}
        </div>
        <Panel className="inspector" title="Deals">
          <p className="muted small">{deals.data ? `${deals.data.length} deal(s) in this workspace.` : "Loading…"} {ws!.kind === "demo" && "These are synthetic."}</p>
          {editor && <Field label="Import deals (CSV)" hint="Columns: external_id, competitor, plan, amount; optional name, segment, region, currency, stage, owner."><input type="file" accept=".csv,text/csv" onChange={(e) => { onDeals(e.target.files?.[0]); e.target.value = ""; }} /></Field>}
          {deals.data && deals.data.length > 0 && <ul className="rows">{deals.data.slice(0, 8).map((x) => <li key={x.id}><span>{x.external_id} <small>{x.competitor} · {x.plan} · {x.stage}</small></span><span>{money(x.currency, x.amount)}</span></li>)}</ul>}
          {imports.data && imports.data.length > 0 && <><h3 className="h-small">Recent imports</h3><ul className="rows">{imports.data.slice(0, 4).map((b) => (
            <li key={b.id}><span>{b.filename} <small>{Object.entries(b.counts).map(([k, v]) => `${v} ${k}`).join(", ")}</small></span>
              {b.status === "committed" && editor ? <button className="btn ghost small" onClick={() => act("rv", () => api(`${base}/imports/${b.id}/revert`, { method: "POST" }), "Import reverted.")}>Revert</button> : <Pill status={b.status} />}</li>))}</ul></>}
        </Panel>
      </div>
      {add && <Dialog title="Add source" onClose={() => setAdd(false)}>
        <form className="stack tight" onSubmit={(e) => { e.preventDefault(); create(); }}>
          <Field label="Competitor"><input required maxLength={120} value={form.competitor} onChange={(e) => setForm({ ...form, competitor: e.target.value })} /></Field>
          <Field label="Source name"><input required maxLength={200} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Pricing page" /></Field>
          <Field label="Region"><input maxLength={40} value={form.region} onChange={(e) => setForm({ ...form, region: e.target.value })} /></Field>
          <Field label="URL (optional, https only)" hint="Fetching needs assisted or bounded mode and the host on the workspace allowlist. Use only sources you are authorised to collect."><input type="url" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} placeholder="https://" /></Field>
          <button className="btn primary" disabled={!!busy}>Add source</button>
        </form></Dialog>}
      {fix && <Dialog title={`Correct ${fix.f.plan} price`} onClose={() => setFix(null)}>
        <p className="muted">The observed value is kept. Your correction is stored separately and can be undone. Cards built on the old value are withdrawn.</p>
        <form className="stack tight" onSubmit={(e) => { e.preventDefault(); act("fix", () => api(`${base}/facts/${fix.f.id}/correct`, { body: { amount: fix.amount } }), "Correction saved.").then(() => setFix(null)); }}>
          <Field label={`Amount (${fix.f.currency} per ${fix.f.billing_unit} per ${fix.f.billing_period})`}><input inputMode="decimal" required value={fix.amount} onChange={(e) => setFix({ ...fix, amount: e.target.value })} /></Field>
          <button className="btn primary" disabled={!!busy}>Save correction</button></form></Dialog>}
      {batch && <Dialog title={`Import preview: ${batch.filename}`} onClose={() => setBatch(null)} wide>
        <p>{Object.entries(batch.counts).map(([k, v]) => `${v} to ${k}`).join(", ")}. Nothing has been written yet.</p>
        <div className="table-wrap tall"><table><thead><tr><th>Line</th><th>Result</th><th>Deal</th><th>Plan</th><th className="num">Amount</th><th>Reason</th></tr></thead>
          <tbody>{batch.rows.map((r: any) => <tr key={r.line}><td>{r.line}</td><td><Pill status={r.action === "reject" ? "rejected" : r.action === "duplicate" ? "duplicate" : "valid"} label={r.action} /></td><td>{r.data.external_id}</td><td>{r.data.plan}</td><td className="num">{r.data.amount}</td><td>{r.reason}</td></tr>)}</tbody></table></div>
        <p className="row-actions"><button className="btn primary" disabled={!!busy || !(batch.counts.create || batch.counts.update)} onClick={() => act("commit", () => api(`${base}/imports/${batch.id}/commit`, { method: "POST" }), "Deals imported. You can revert this import later.").then(() => setBatch(null))}>Import valid rows</button>
          <button className="btn ghost" onClick={() => setBatch(null)}>Cancel</button></p></Dialog>}
    </>
  );
}
