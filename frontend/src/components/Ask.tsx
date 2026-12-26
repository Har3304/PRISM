import { FormEvent, useState } from "react";
import { api, ApiError, money } from "../api";
import { useApp, useData } from "../state";
import { canEdit, useAct } from "./common";
import { Dialog, Pill } from "./ui";

export interface AskEntry { q: string; a?: any; error?: string; trace?: any[]; preview?: any }

/** Context-aware Ask panel. Answers come with evidence links; any change is previewed before it is applied. */
export function AskPanel({ log, setLog, onClose }: { log: AskEntry[]; setLog: (f: (l: AskEntry[]) => AskEntry[]) => void; onClose: () => void }) {
  const { ws, route, go, role, shown } = useApp();
  const changeId = route.change ?? shown;
  const base = `/api/w/${ws!.id}`;
  const sugg = useData<any>(`${base}/ask/suggestions${changeId ? `?change_id=${changeId}` : ""}`);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const { act } = useAct();

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    setBusy(true); setQ("");
    const idx = log.length;
    setLog((l) => [...l, { q: question }]);
    const patch = (p: Partial<AskEntry>) => setLog((l) => l.map((e, i) => (i === idx ? { ...e, ...p } : e)));
    try {
      const a = await api<any>(`${base}/ask`, { body: { question, change_id: changeId } });
      const t = await api<any>(`${base}/runs/${a.run_id}/trace`);
      patch({ a, trace: t.events });
    } catch (e) { patch({ error: e instanceof ApiError ? e.message : "Could not get an answer." }); }
    finally { setBusy(false); }
  }
  const open = (ref: any) => {
    if (ref.type === "change") go({ page: "signals", change: ref.id });
    else if (ref.type === "deal") go({ page: "exposure" });
    else if (ref.type === "card") go({ page: "briefing" });
    else if (ref.type === "source") go({ page: "sources" });
    onClose();
  };
  const preview = (i: number, p: any) => act("preview", async () => {
    const pa = await api<any>(`${base}/changes/${p.change_id}/actions`, { body: { action: p.action } });
    setLog((l) => l.map((e, j) => (j === i ? { ...e, preview: pa } : e)));
  });
  const apply = (i: number, pa: any) => act("apply", async () => {
    const done = await api<any>(`${base}/actions/${pa.id}/apply`, { method: "POST" });
    setLog((l) => l.map((e, j) => (j === i ? { ...e, preview: done } : e)));
  }, "Draft created. It still needs human review.");

  return (
    <Dialog title="Ask PRISM" onClose={onClose} side>
      <p className="muted small">Answers are built from this workspace's records. {ws!.mode === "offline" ? "Offline mode: a fixed rule planner chooses the lookups; no model is called." : "A model may choose the lookups if one is configured and authorised; a verifier checks its answer."}</p>
      <div className="chips" aria-label="Suggested questions">
        {(sugg.data?.questions ?? []).map((s: string) => <button key={s} className="chip" onClick={() => ask(s)} disabled={busy}>{s}</button>)}
      </div>
      <div className="ask-log" aria-live="polite">
        {log.map((e, i) => (
          <article key={i} className="ask-entry">
            <p className="ask-q"><span className="eyebrow">You asked</span>{e.q}</p>
            {!e.a && !e.error && <p className="muted" role="status">Looking up records…</p>}
            {e.error && <p className="note-bad" role="alert">{e.error}</p>}
            {e.a && (
              <>
                <p className="ask-a" data-testid="ask-answer">{e.a.answer}</p>
                <p className="ask-meta"><Pill status={e.a.status} label={e.a.status === "deterministic" ? "from records" : e.a.status} /> <span className="muted small">{e.a.planner}</span></p>
                {e.a.challenges.length > 0 && (
                  <div className="challenge"><strong>Verifier withheld {e.a.challenges.length} model statement{e.a.challenges.length === 1 ? "" : "s"}</strong>
                    <ul>{e.a.challenges.map((c: any, k: number) => <li key={k}>“{c.claim}” - {c.reason}</li>)}</ul></div>
                )}
                {e.a.evidence.length > 0 && (
                  <p className="chips" aria-label="Evidence">{e.a.evidence.map((r: any, k: number) => (
                    <button key={k} className="chip link" onClick={() => open(r)}>{r.type} {r.type === "deal" ? r.id : r.id.slice(0, 6)}</button>))}</p>
                )}
                {e.trace && (
                  <details><summary>How this was answered ({e.trace.filter((t) => t.type === "tool_call").length} lookups)</summary>
                    <ol className="trace">{e.trace.map((t) => (
                      <li key={t.seq}><span className="role">{t.role}</span> <code>{t.tool ?? t.type}</code> <span className="origin">{t.origin}</span><br /><span className="muted small">{t.decision}</span></li>))}</ol>
                  </details>
                )}
                {canEdit(role) && e.a.proposed_actions.map((p: any) => !e.preview && (
                  <button key={p.action} className="btn small" onClick={() => preview(i, p)}>{p.label}</button>
                ))}
                {e.preview && (
                  <div className="preview-box"><span className="eyebrow">Preview - {e.preview.status === "applied" ? "applied" : "nothing changed yet"}</span>
                    <p>Would save exposure {money(e.preview.preview.currency, e.preview.preview.exposure_total)} across {e.preview.preview.applicable_count} deal(s){e.preview.preview.diff.previous_total != null ? `, previously ${money(e.preview.preview.currency, e.preview.preview.diff.previous_total)}` : ""} and create a briefing <b>draft</b>. Deals added: {e.preview.preview.diff.added.join(", ") || "none"}; removed: {e.preview.preview.diff.removed.join(", ") || "none"}.</p>
                    {e.preview.status === "pending" && <button className="btn primary small" onClick={() => apply(i, e.preview)}>Apply</button>}
                  </div>
                )}
              </>
            )}
          </article>
        ))}
      </div>
      <form className="ask-form" onSubmit={(ev: FormEvent) => { ev.preventDefault(); ask(q); }}>
        <label className="sr" htmlFor="ask-input">Your question</label>
        <input id="ask-input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about the selected change" maxLength={500} />
        <button className="btn primary" disabled={busy || !q.trim()}>Ask</button>
      </form>
    </Dialog>
  );
}
