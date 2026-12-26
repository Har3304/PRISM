import { useEffect, useState } from "react";
import { api, ApiError, money } from "../api";
import { SegmentBars } from "../components/Chart";
import { canEdit, ChangeKpis, DecisionNote, exportChange, PageHead, useAct, useChanges } from "../components/common";
import { Empty, Loading, Panel, Pill, Problem } from "../components/ui";
import { useApp } from "../state";

interface Assume { stages: string[]; match_region: boolean; overrides: Record<string, string> }
// Unsaved assumption edits are kept per change for the session, so switching theme or page does not lose them.
const drafts = new Map<string, Assume>();

export function Exposure() {
  const { role, go, toast } = useApp();
  const { base, list, detail } = useChanges();
  const { act, busy } = useAct();
  const d = detail.data;
  const saved: Assume | null = d?.exposure?.assumptions ?? null;
  const [a, setA] = useState<Assume | null>(null);
  const [preview, setPreview] = useState<any | null>(null);
  const [perr, setPerr] = useState<string | null>(null);
  const [edit, setEdit] = useState<{ id: string; value: string } | null>(null);
  const id = d?.id as string | undefined;

  useEffect(() => { if (id) setA(drafts.get(id) ?? saved ?? { stages: ["open"], match_region: true, overrides: {} }); setPreview(null); /* eslint-disable-next-line */ }, [id, d?.exposure?.id]);
  const dirty = !!a && !!saved && JSON.stringify(norm(a)) !== JSON.stringify(norm(saved));
  const usable = d && d.classification === "material" && d.valid;

  useEffect(() => {
    if (!id || !a || !usable) return;
    if (dirty) drafts.set(id, a); else drafts.delete(id);
    if (!dirty && d?.exposure) { setPreview(null); setPerr(null); return; }
    let live = true;
    api(`${base}/changes/${id}/exposure/preview`, { body: a }).then((p) => live && (setPreview(p), setPerr(null)), (e) => live && setPerr(e instanceof ApiError ? e.message : "Preview failed"));
    return () => { live = false; };
    // eslint-disable-next-line
  }, [JSON.stringify(a), id, usable, d?.exposure?.input_hash]);

  if (list.error && !list.data) return <><PageHead title="Deal exposure" /><Problem error={list.error} retry={list.reload} /></>;
  if (!d) return <><PageHead title="Deal exposure" />{detail.loading || list.loading ? <Loading /> : <Empty title="No change selected" action={<button className="btn" onClick={() => go({ page: "signals" })}>Go to market signals</button>}>Exposure is computed for one material change at a time.</Empty>}</>;

  const view = preview ?? d.exposure;
  const editor = canEdit(role);
  const save = () => act("save", async () => { await api(`${base}/changes/${d.id}/exposure`, { body: a }); drafts.delete(d.id); }, "Assumption saved. Any earlier card for this change was withdrawn.");
  const draftCard = () => act("card", async () => { await api(`${base}/changes/${d.id}/card`, { method: "POST" }); go({ page: "briefing" }); }, "Briefing draft created.");
  const saveDeal = () => edit && act("deal", async () => { await api(`${base}/deals/${edit.id}`, { method: "PATCH", body: { amount: edit.value } }); setEdit(null); }, (r: any) => r.invalidated.cards ? "Deal updated. The card built on the old value was withdrawn." : "Deal updated.");
  const toggle = (x: any) => setA((cur) => {
    const o = { ...cur!.overrides };
    const ruleDecision = x.decided_by === "human" ? (x.decision === "include" ? "exclude" : "include") : x.decision;
    if (o[x.external_id]) delete o[x.external_id]; else o[x.external_id] = ruleDecision === "include" ? "exclude" : "include";
    return { ...cur!, overrides: o };
  });
  const doExport = (k: "json" | "csv") => exportChange(base, d.id, k).catch((e) => toast(e instanceof ApiError ? e.message : "Export failed", "bad"));

  return (
    <>
      <PageHead title="Deal exposure" />
      <ChangeKpis d={preview ? { ...d, exposure: { ...preview, status: "valid" } } : d} />
      {preview && d.exposure && <p className="banner" role="status"><Pill status="preview" label="unsaved assumption" /> Figures above show your edited assumption. Saved value: {money(d.exposure.currency, d.exposure.exposure_total)}.
        <button className="btn ghost small" onClick={() => { drafts.delete(d.id); setA(saved); }}>Discard edit</button></p>}
      {!usable && <p className="banner bad" role="status"><Pill status="invalid" /> {d.classification === "cosmetic" ? "This is a cosmetic change, so no deal is exposed." : `This change is no longer valid (${d.invalid_reason}). Exposure cannot be computed from withdrawn evidence.`}</p>}
      <div className="layout">
        <Panel title="Deal exposure" aside={<span className="pill">{view ? `${view.deals.length} records` : "not computed"}</span>}>
          {!view ? (perr ? <p className="note-bad">{perr}</p> : usable ? <Loading label="Calculating" /> : <Empty title="Nothing to show" />) : (
            <div className="table-wrap">
              <table className="deals">
                <caption className="sr">Deals that reference {d.competitor}, with the decision for each</caption>
                <thead><tr><th>Record</th><th>Segment</th><th>Plan</th><th className="num">Value</th><th>Decision</th>{editor && usable && <th><span className="sr">Actions</span></th>}</tr></thead>
                <tbody>
                  {view.deals.map((x: any) => (
                    <tr key={x.external_id} className={x.decision === "include" ? "hit" : ""} data-testid={`deal-${x.external_id}`}>
                      <td data-label="Record"><b>{x.external_id}</b><small>{x.name}</small></td>
                      <td data-label="Segment">{x.segment || "–"}</td>
                      <td data-label="Plan">{x.plan}</td>
                      <td data-label="Value" className="num">
                        {edit?.id === x.deal_id ? (
                          <form className="inline" onSubmit={(e) => { e.preventDefault(); saveDeal(); }}>
                            <input aria-label={`Value of ${x.external_id}`} inputMode="decimal" value={edit!.value} onChange={(e) => setEdit({ id: x.deal_id, value: e.target.value })} autoFocus />
                            <button className="btn small primary" disabled={busy === "deal"}>Save</button><button type="button" className="btn small ghost" onClick={() => setEdit(null)}>Cancel</button>
                          </form>
                        ) : money(x.currency, x.amount)}
                      </td>
                      <td data-label="Decision"><Pill status={x.decision} /> <small>{x.reason}{x.decided_by === "human" ? " · set by a person" : ""}</small></td>
                      {editor && usable && <td className="actions">
                        <button className="btn ghost small" onClick={() => toggle(x)}>{a?.overrides[x.external_id] ? "Use rule" : x.decision === "include" ? "Exclude" : "Include"}</button>
                        <button className="btn ghost small" onClick={() => setEdit({ id: x.deal_id, value: x.amount })}>Edit value</button>
                      </td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {editor && usable && a && (
            <fieldset className="assume">
              <legend>Assumption <small>(yours to edit)</small></legend>
              {["open", "won", "lost"].map((s) => (
                <label key={s} className="check"><input type="checkbox" checked={a.stages.includes(s)} disabled={a.stages.length === 1 && a.stages.includes(s)}
                  onChange={(e) => setA({ ...a, stages: e.target.checked ? [...a.stages, s] : a.stages.filter((x) => x !== s) })} /> Count {s} deals</label>
              ))}
              <label className="check"><input type="checkbox" checked={a.match_region} onChange={(e) => setA({ ...a, match_region: e.target.checked })} /> Only deals in the change's region</label>
              <div className="assume-actions">
                <button className="btn primary" onClick={save} disabled={!!busy || (!dirty && !!d.exposure && d.exposure.status === "valid")}>{d.exposure?.status === "valid" ? "Save assumption" : "Compute exposure"}</button>
                <button className="btn" onClick={draftCard} disabled={!!busy || dirty || d.exposure?.status !== "valid"}>Draft briefing</button>
              </div>
            </fieldset>
          )}
        </Panel>
        <Panel className="inspector" label="Decision note">
          <DecisionNote d={d} />
          {view && usable && <><h3 className="h-small">By segment</h3><SegmentBars e={view} /></>}
          {d.exposure && <p className="small"><Pill status={d.exposure.status} label={`saved exposure ${d.exposure.status}`} /> {d.exposure.invalid_reason}</p>}
          <p className="muted small">{view?.loss_forecast_note ?? "Exposure is the combined value of open deals that reference the changed plan."}</p>
          {d.exposure && <div className="export"><span className="eyebrow">Take it to the meeting</span>
            <button className="btn small" onClick={() => doExport("json")} data-testid="export-json">Decision record (JSON)</button>
            <button className="btn small" onClick={() => doExport("csv")}>Deal table (CSV)</button></div>}
        </Panel>
      </div>
    </>
  );
}
const norm = (a: Assume) => ({ stages: [...a.stages].sort(), match_region: a.match_region, overrides: Object.fromEntries(Object.entries(a.overrides).sort()) });
