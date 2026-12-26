import { ReactNode, useEffect, useState } from "react";
import { api, ApiError, download, money, pct } from "../api";
import { useApp, useData } from "../state";
import { Dialog, Eyebrow, Kpis, Pill } from "./ui";

export const canEdit = (role: string) => role === "admin" || role === "analyst";
export const canReview = (role: string) => role === "admin" || role === "reviewer";

/** The change list and the selected change, shared by the three main views so selection survives navigation. */
export function useChanges() {
  const { ws, route, setShown } = useApp();
  const base = ws ? `/api/w/${ws.id}` : null;
  const list = useData<any[]>(base && `${base}/changes`);
  const rows = list.data ?? [];
  const selectedId = (route.change && rows.some((c) => c.id === route.change) ? route.change : null)
    ?? rows.find((c) => c.classification === "material" && !c.duplicate_of_id && c.valid)?.id
    ?? rows.find((c) => c.classification === "material")?.id ?? rows[0]?.id ?? null;
  const detail = useData<any>(base && selectedId ? `${base}/changes/${selectedId}` : null);
  // Tell the rest of the app (the Ask panel) which change is on screen, without turning an automatic pick into a sticky choice.
  useEffect(() => { setShown(selectedId); }, [selectedId, setShown]);
  return { base: base!, list, rows, selectedId, detail };
}

export function PageHead({ title, children }: { title: string; children?: ReactNode }) {
  const { ws } = useApp();
  return (
    <div className="page-head">
      <div>
        <Eyebrow>Competitive intelligence <span aria-hidden="true">/</span> {ws?.kind === "demo" ? "Demo" : ws?.name}</Eyebrow>
        <h1>{title}</h1>
      </div>
      <div className="page-head-aside">
        {children}
        {ws?.kind === "demo" && <span className="pill tone-accent" title="Every record in this workspace is synthetic"><span aria-hidden="true">●</span> Synthetic workspace</span>}
      </div>
    </div>
  );
}

/** KPI strip. Every figure is read from the stored exposure of the selected change; nothing is hardcoded. */
export function ChangeKpis({ d }: { d: any | null }) {
  const e = d?.exposure;
  const off = e && e.status !== "valid";
  const hint = off ? `no longer valid: ${e.invalid_reason ?? e.status}` : undefined;
  const none = d && d.classification === "cosmetic" ? "No price change" : "–";
  return (
    <div className={off ? "kpis-off" : ""}>
      <Kpis items={[
        { k: "growth", value: e ? (e.growth.pct_defined ? pct(e.growth.pct) : "n/a") : none, label: "Seat price change", hint: e && !e.growth.pct_defined ? e.growth.note : hint },
        { k: "deals", value: e ? e.applicable_count : "–", label: "Applicable deals", hint: e ? hint : d?.classification === "material" ? "not computed yet" : undefined },
        { k: "exposure", value: e ? money(e.currency, e.exposure_total) : "–", label: "Exposure", hint: e ? hint ?? "combined value, not a loss forecast" : undefined },
      ]} />
    </div>
  );
}

export function DecisionNote({ d }: { d: any }) {
  const e = d.exposure, g = e?.growth;
  let head = d.reason;
  if (d.classification === "material" && g?.delta && d.plan) {
    const up = !String(g.delta).startsWith("-");
    head = `${d.plan} plan ${g.delta === "0" ? "billing changed" : `${up ? "increased" : "decreased"} by ${money(g.after.currency, String(g.delta).replace("-", ""))}`}${g.billing_period_changed ? " (per month)" : ""}`;
  } else if (d.classification === "cosmetic") head = "Text edit, no pricing change";
  return (
    <>
      <Eyebrow>Decision note</Eyebrow>
      <h3 className="note-title">{head}</h3>
      {!d.valid ? <p className="note-bad"><Pill status="invalid" /> This change is no longer evidence: {d.invalid_reason}. Figures and cards derived from it have been withdrawn.</p>
        : d.classification === "cosmetic" ? <p>{d.reason}. No deal is affected and no alert was raised.</p>
        : e ? <p>{e.applicable_count} deal{e.applicable_count === 1 ? "" : "s"} use{e.applicable_count === 1 ? "s" : ""} this plan. Exposure measures their combined value. No revenue loss has been established.</p>
        : <p>A tracked price changed. Compute exposure to see which open deals reference this plan.</p>}
    </>
  );
}

/** Wrap a mutation: toast the outcome, refresh views, never leave the user guessing. */
export function useAct() {
  const { toast, bump } = useApp();
  const [busy, setBusy] = useState<string | null>(null);
  async function act<T>(key: string, fn: () => Promise<T>, done?: string | ((r: T) => string)): Promise<T | undefined> {
    setBusy(key);
    try {
      const r = await fn();
      if (done) toast(typeof done === "string" ? done : done(r), "ok");
      bump();
      return r;
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Something went wrong. Nothing was changed.", "bad");
      bump();
      return undefined;
    } finally { setBusy(null); }
  }
  return { act, busy };
}

export function EvidenceDialog({ c, onClose }: { c: any; onClose: () => void }) {
  return (
    <Dialog title="Evidence" onClose={onClose}>
      <dl className="dl">
        <dt>Source</dt><dd>{c.source_name}</dd>
        <dt>Source date</dt><dd>{c.source_date}</dd>
        <dt>Capture</dt><dd>version {c.snapshot_version}, passage {c.passage_index + 1}</dd>
        <dt>Kind</dt><dd>{c.fact_kind === "human_correction" ? "Human correction of an observed value" : "Observed fact"}</dd>
      </dl>
      <blockquote className="quote">{c.quote}</blockquote>
    </Dialog>
  );
}

export async function exportChange(base: string, id: string, kind: "json" | "csv") {
  const text = await api<string>(`${base}/changes/${id}/export.${kind}`, { raw: true });
  download(`prism-${kind === "json" ? "decision" : "exposure"}-${id.slice(0, 8)}.${kind}`, text, kind === "json" ? "application/json" : "text/csv");
}
