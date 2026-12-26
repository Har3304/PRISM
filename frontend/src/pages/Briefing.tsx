import { useEffect, useState } from "react";
import { api, day, when } from "../api";
import { canEdit, canReview, ChangeKpis, EvidenceDialog, PageHead, useAct, useChanges } from "../components/common";
import { Empty, Eyebrow, Loading, Panel, Pill, Problem } from "../components/ui";
import { useApp } from "../state";
import { PresetGrid } from "../theme/Studio";

const STATUS_LABEL: Record<string, string> = { draft: "Draft · internal", pending_review: "In review · internal", approved: "Approved for sales", invalid: "Withdrawn", expired: "Expired" };
const edits = new Map<string, string[]>(); // unsaved wording per card, kept across theme and page switches

export function Briefing() {
  const { role, go, me, saved, draft, setDraft, setStudio } = useApp();
  const { base, list, detail } = useChanges();
  const { act, busy } = useAct();
  const d = detail.data, card = d?.card;
  const [text, setText] = useState<string[] | null>(null);
  const [cite, setCite] = useState<any | null>(null);
  const [note, setNote] = useState("");
  useEffect(() => { setText(card ? edits.get(card.id) ?? null : null); }, [card?.id, card?.updated_at]);

  if (list.error && !list.data) return <><PageHead title="Sales briefing" /><Problem error={list.error} retry={list.reload} /></>;
  if (!d) return <><PageHead title="Sales briefing" />{detail.loading || list.loading ? <Loading /> : <Empty title="No change selected" action={<button className="btn" onClick={() => go({ page: "signals" })}>Go to market signals</button>} />}</>;

  const editable = card && canEdit(role) && ["draft", "pending_review"].includes(card.status);
  const pending = card?.approvals.find((a: any) => a.status === "pending");
  const points: any[] = card?.talking_points ?? [];
  const cur = text ?? points.map((p) => p.text);
  const dirty = !!text && JSON.stringify(text) !== JSON.stringify(points.map((p) => p.text));
  const setLine = (i: number, v: string) => { const n = cur.map((t, j) => (j === i ? v : t)); setText(n); edits.set(card.id, n); };
  const saveText = () => act("save", async () => {
    await api(`${base}/cards/${card.id}`, { method: "PATCH", body: { talking_points: points.map((p, i) => ({ text: cur[i], citation_fact_ids: p.citations.map((c: any) => c.fact_id) })) } });
    edits.delete(card.id); setText(null);
  }, pending ? "Saved. The pending approval was cancelled because the wording changed." : "Wording saved.");
  const request = () => act("req", () => api(`${base}/cards/${card.id}/request-approval`, { method: "POST" }), "Sent for review. Nothing is shared with sales until it is approved.");
  const decide = (decision: string) => act(decision, () => api(`${base}/approvals/${pending.id}/decide`, { body: { decision, note } }), decision === "approve" ? "Approved. The briefing is now in the presenter view." : "Sent back to draft.");
  const makeCard = () => act("card", () => api(`${base}/changes/${d.id}/card`, { method: "POST" }), "Briefing draft created.");

  return (
    <>
      <PageHead title="Sales briefing" />
      <ChangeKpis d={d} />
      <div className="layout">
        <Panel title="Sales briefing" aside={card ? <Pill status={card.status} label={STATUS_LABEL[card.status]} /> : undefined}>
          {!card ? (
            <Empty title="No briefing for this change yet" action={canEdit(role) && d.exposure?.status === "valid" ? <button className="btn primary" onClick={makeCard} disabled={!!busy}>Draft briefing</button> : <button className="btn" onClick={() => go({ page: "exposure" })}>Open deal exposure</button>}>
              {d.classification === "cosmetic" ? "Cosmetic changes do not get a briefing." : d.exposure?.status === "valid" ? "Exposure is ready; a draft can be created from it." : "Compute exposure first; the draft cites the same evidence."}
            </Empty>
          ) : (
            <>
              {["invalid", "expired"].includes(card.status) && <p className="banner bad" role="alert"><Pill status={card.status} /> This card was withdrawn: {card.invalid_reason}. It is no longer visible to sales.{" "}
                {canEdit(role) && d.valid && <button className="btn small" onClick={() => go({ page: "exposure" })}>Recompute exposure</button>}</p>}
              <article className="sheet">
                <Eyebrow>Decision note</Eyebrow>
                <h3 data-testid="card-title">{card.title}</h3>
                <ol className="points">
                  {points.map((p, i) => (
                    <li key={i}>
                      {editable ? <textarea aria-label={`Talking point ${i + 1}`} value={cur[i] ?? ""} onChange={(e) => setLine(i, e.target.value)} rows={3} maxLength={600} /> : <p>{p.text}</p>}
                      <span className="chips">{p.citations.map((c: any) => (
                        <button key={c.fact_id} className="chip link" onClick={() => setCite(c)}>{c.label}: {c.source_name}, {c.source_date}</button>))}</span>
                    </li>
                  ))}
                </ol>
                {editable && dirty && <p className="row-actions"><button className="btn primary small" onClick={saveText} disabled={!!busy || cur.some((t) => !t.trim())}>Save wording</button>
                  <button className="btn ghost small" onClick={() => { edits.delete(card.id); setText(null); }}>Discard</button><span className="muted small">Unsaved edit - kept while you switch theme or page.</span></p>}
              </article>
              <dl className="dl meta">
                <dt>Owner</dt><dd>{card.owner_id === me?.user.id ? "You" : card.owner_id ? "A workspace member" : "Automation (unassigned)"}</dd>
                <dt>Review due</dt><dd>{day(card.review_deadline)}</dd>
                <dt>Expires</dt><dd>{day(card.expires_at)} <small>then withdrawn automatically</small></dd>
                <dt>Written by</dt><dd>{card.origin === "rule" ? "Template from cited facts (no model)" : "Model draft"}</dd>
              </dl>
              <details className="internal" open><summary>Internal notes <small>(never shown in the presenter view)</small></summary>
                <ul>{card.internal_notes.map((n: string, i: number) => <li key={i}>{n}</li>)}</ul></details>
              <div className="approval" aria-live="polite">
                {card.status === "draft" && canEdit(role) && <button className="btn primary" onClick={request} disabled={!!busy || dirty} data-testid="request-approval">Request approval</button>}
                {pending && (
                  <div className="review-box">
                    <p><Pill status="pending" label="Awaiting human review" /> Requested {when(pending.created_at)}; valid until {when(pending.expires_at)} and only for the current wording and evidence.</p>
                    {canReview(role) ? (
                      <>
                        <label className="field"><span>Review note (optional)</span><input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} /></label>
                        <p className="row-actions"><button className="btn primary" onClick={() => decide("approve")} disabled={!!busy || dirty} data-testid="approve">Approve for sales</button>
                          <button className="btn" onClick={() => decide("reject")} disabled={!!busy}>Send back</button></p>
                      </>
                    ) : <p className="muted">A reviewer or admin needs to decide.</p>}
                  </div>
                )}
                {card.status === "approved" && <p><Pill status="approved" label="Approved" /> Visible in the presenter view until {day(card.expires_at)}. <button className="btn small" onClick={() => go({ page: "present" })}>Open presenter view</button></p>}
              </div>
              {card.approvals.length > 0 && <details><summary>Review history ({card.approvals.length})</summary>
                <ul className="rows">{card.approvals.map((a: any) => <li key={a.id}><span>{when(a.created_at)} <small>{a.note}</small></span><Pill status={a.status} /></li>)}</ul></details>}
            </>
          )}
        </Panel>
        <Panel className="inspector" label="Appearance">
          <Eyebrow>Appearance studio</Eyebrow>
          <h3 className="note-title">Theme</h3>
          <p>Choose a preset for every view. Your review above stays open while you switch.</p>
          <PresetGrid value={(draft ?? saved).preset} onPick={(preset) => setDraft({ ...(draft ?? saved), preset })} />
          <p className="row-actions"><button className="btn small" onClick={() => setStudio(true)}>More options</button>{draft && <span className="muted small">Previewing - open More options to apply or undo.</span>}</p>
        </Panel>
      </div>
      {cite && <EvidenceDialog c={cite} onClose={() => setCite(null)} />}
    </>
  );
}
