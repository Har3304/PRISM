import { useEffect, useRef, useState } from "react";
import { api, RunEvent, streamRun } from "../api";
import { useApp, useData } from "../state";
import { canEdit, useAct } from "./common";
import { Pill } from "./ui";

/** Replay controls and live activity. Every line shown is a stored run event; nothing is simulated. */
export function RunBar() {
  const { ws, role, activeRun, setActiveRun, bump, toast } = useApp();
  const base = `/api/w/${ws!.id}`;
  const sources = useData<any[]>(`${base}/sources`);
  const { act, busy } = useAct();
  const [run, setRun] = useState<any | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [price, setPrice] = useState("31");
  const abort = useRef<AbortController | null>(null);

  const target = sources.data?.find((s) => s.staged > 0 && s.status === "active");
  const staged = sources.data?.reduce((n, s) => n + s.staged, 0) ?? 0;

  async function loadTrace(id: string) {
    const t = await api<any>(`${base}/runs/${id}/trace`);
    setRun(t.run); setEvents(t.events);
    return t.run;
  }
  function follow(id: string) {
    abort.current?.abort();
    const ac = (abort.current = new AbortController());
    let lastBump = 0;
    streamRun(ws!.id, id, (e) => {
      setEvents((prev) => (prev.some((p) => p.seq === e.seq) ? prev : [...prev, e]));
      if (Date.now() - lastBump > 400) { lastBump = Date.now(); bump(); }
    }, (r) => { setRun(r); bump(); if (r.status === "failed") toast(`Run failed: ${r.error}`, "bad"); }, ac.signal);
  }
  useEffect(() => {
    if (!activeRun) { setRun(null); setEvents([]); return; }
    // A short run can finish before this first read returns; in that case refresh the views now instead of waiting for a stream.
    loadTrace(activeRun).then((r) => { if (r.status === "running" || r.status === "queued") follow(activeRun); else bump(); }).catch(() => setActiveRun(null));
    return () => abort.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeRun, ws!.id]);

  const open = run && ["paused", "interrupted", "failed"].includes(run.status);
  const live = run && ["running", "queued"].includes(run.status);

  const step = () => act("step", async () => {
    let id = open ? run.id : null;
    if (!id) {
      const r = await api<any>(`${base}/runs`, { body: { source_id: target!.id, step_mode: true } });
      id = r.id; setActiveRun(id);
    }
    await api(`${base}/runs/${id}/advance`, { body: { steps: 1 } });
    await loadTrace(id!);
  });
  const runAll = () => act("all", async () => {
    if (open) { await api(`${base}/runs/${run.id}/resume`, { method: "POST" }); await loadTrace(run.id); return; }
    const r = await api<any>(`${base}/runs`, { body: { source_id: target!.id }, headers: { "Idempotency-Key": crypto.randomUUID() } });
    setRun(r); setEvents([]);
    if (activeRun === r.id) follow(r.id); else setActiveRun(r.id);
  });
  const cancel = () => act("cancel", async () => { await api(`${base}/runs/${run.id}/cancel`, { method: "POST" }); await loadTrace(run.id); }, "Run cancelled. Completed steps were kept.");
  const reset = () => act("reset", async () => { await api(`${base}/demo/reset`, { method: "POST" }); setActiveRun(null); }, "Demo reset to its starting state.");
  const alt = () => act("alt", () => api(`${base}/demo/capture`, { body: { team_price: price } }), "New capture staged. Step or run to process it.");

  const editor = canEdit(role);
  const last = events[events.length - 1];
  if (!sources.data) return null;
  const nothing = !target && !run;
  return (
    <section className="runbar" aria-label="Replay and live activity">
      <div className="runbar-main">
        <div className="runbar-status" aria-live="polite">
          {run ? (<><Pill status={run.status} /> <span><b>{run.steps_done}/{run.steps_total}</b> steps{run.next_step && !live ? <> · next: <b>{run.next_step}</b></> : null}</span></>)
            : staged ? <span><b>{staged}</b> capture{staged === 1 ? "" : "s"} staged and not yet analysed</span>
            : <span className="muted">No captures waiting. {ws!.kind === "demo" ? "Stage another price below, or reset the demo." : "Add a capture in Sources."}</span>}
          {run && <progress max={Math.max(run.steps_total, 1)} value={run.steps_done} aria-label="Run progress" />}
          {run && !open && !live && staged > 0 && <span><b>{staged}</b> new capture{staged === 1 ? "" : "s"} staged</span>}
        </div>
        {editor && (
          <div className="runbar-actions">
            <button className="btn" onClick={step} disabled={!!busy || live || (!open && !target)} data-testid="step">Step</button>
            <button className="btn primary" onClick={runAll} disabled={!!busy || live || (!open && !target)} data-testid="run-all">{open ? "Finish run" : "Run all"}</button>
            {(open || live) && <button className="btn ghost" onClick={cancel} disabled={busy === "cancel"}>Cancel</button>}
            {ws!.kind === "demo" && role === "admin" && <button className="btn ghost" onClick={reset} disabled={!!busy || live} data-testid="reset-demo">Reset demo</button>}
          </div>
        )}
      </div>
      {last && (
        <ol className="activity" aria-label="Run activity">
          {events.slice(-4).map((e) => (
            <li key={e.seq} className="activity-row">
              <span className="role">{e.role}</span>
              <span className="what">{e.decision || e.tool}</span>
              <span className="origin" title="Who produced this step">{e.origin}</span>
            </li>
          ))}
        </ol>
      )}
      {ws!.kind === "demo" && editor && !live && !open && (nothing || !target) && (
        <form className="alt" onSubmit={(e) => { e.preventDefault(); alt(); }}>
          <label htmlFor="alt-price">Try your own input: new Team price (USD per seat per month)</label>
          <input id="alt-price" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} pattern="[0-9]+(\.[0-9]{1,2})?" required />
          <button className="btn" disabled={!!busy}>Stage capture</button>
        </form>
      )}
    </section>
  );
}
