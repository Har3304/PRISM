import { money, pct } from "../api";
import { SegmentBars, PriceChart } from "../components/Chart";
import { canEdit, ChangeKpis, DecisionNote, PageHead, useAct, useChanges } from "../components/common";
import { SplitDiff } from "../components/Diff";
import { RunBar } from "../components/RunBar";
import { Empty, Loading, Panel, Pill, Problem } from "../components/ui";
import { api } from "../api";
import { useApp } from "../state";

const FILTERS = [["all", "All"], ["material", "Material"], ["cosmetic", "Cosmetic"]] as const;

export function Signals() {
  const { route, go, role, setAsk, ws } = useApp();
  const { base, list, rows, selectedId, detail } = useChanges();
  const { act, busy } = useAct();
  const shown = rows.filter((c) => route.filter === "all" || c.classification === route.filter);
  const d = detail.data;
  const compute = () => act("compute", async () => {
    await api(`${base}/changes/${d.id}/exposure`, { body: {} });
    await api(`${base}/changes/${d.id}/card`, { method: "POST" });
  }, "Exposure computed and a briefing draft created.");

  return (
    <>
      <PageHead title="Market signals" />
      <RunBar />
      <ChangeKpis d={d ?? null} />
      {list.error && <Problem error={list.error} retry={list.reload} stale={list.stale} />}
      <div className="layout three">
        <Panel title="Change timeline" aside={
          <span className="seg small" role="radiogroup" aria-label="Filter changes">
            {FILTERS.map(([k, label]) => <button key={k} role="radio" aria-checked={route.filter === k} className={route.filter === k ? "on" : ""} onClick={() => go({ filter: k }, true)}>{label}</button>)}
          </span>}>
          {list.loading && !list.data ? <Loading label="Loading changes" /> : shown.length === 0 ? (
            <Empty title={rows.length ? "Nothing matches this filter" : "No changes yet"}>
              {rows.length ? "Switch the filter to see other changes." : ws?.kind === "demo" ? "Two synthetic captures are staged. Press Step to walk through them, or Run all." : "Add a competitor source and two captures in Sources, then run the analysis."}
            </Empty>
          ) : (
            <ol className="timeline">
              {shown.map((c) => (
                <li key={c.id} className="enter">
                  <button className={`tl ${c.id === selectedId ? "on" : ""} ${c.valid ? "" : "off"}`} aria-current={c.id === selectedId ? "true" : undefined} onClick={() => go({ change: c.id })} data-testid={`change-${c.classification}`}>
                    <span className="tl-top"><Pill status={c.valid ? c.classification : "invalid"} label={c.valid ? c.classification : `${c.classification}, withdrawn`} /><time>{c.effective_date}</time></span>
                    <span className="tl-title">{c.classification === "material" ? `${c.competitor} · ${c.plan}` : `${c.competitor} · page text`}</span>
                    <span className="tl-reason">{c.reason}</span>
                    {c.exposure && <span className="tl-meta">{c.exposure.growth_pct != null && `${pct(c.exposure.growth_pct)} · `}{c.exposure.applicable_count} deals · {money(c.exposure.currency, c.exposure.exposure_total)}{c.card_status && ` · card ${c.card_status.replace("_", " ")}`}</span>}
                    {c.duplicate_of_id && <span className="tl-meta">Same announcement as an earlier change</span>}
                  </button>
                </li>
              ))}
            </ol>
          )}
        </Panel>

        <div className="stack">
          {detail.error ? <Problem error={detail.error} retry={detail.reload} stale={detail.stale} /> : !d ? (detail.loading ? <Panel><Loading label="Loading change" /></Panel> : <Panel><Empty title="Select a change">The before and after passages appear here.</Empty></Panel>) : (
            <>
              <Panel title="Evidence" aside={<span className="pill">{d.source_name}</span>} label="Split-page diff">
                <SplitDiff d={d} />
                <p className="muted small">Analyst: {d.reason}. Effective {d.effective_date}; captured {d.captured_at?.slice(0, 10)}.</p>
              </Panel>
              {d.price_history.length > 0 && <Panel title="Price history" aside={<span className="pill">{d.plan}</span>}><PriceChart history={d.price_history} plan={d.plan} /></Panel>}
            </>
          )}
        </div>

        <Panel className="inspector" label="Decision note">
          {!d ? <Empty title="No change selected" /> : (
            <>
              <DecisionNote d={d} />
              {d.classification === "material" && d.valid && !d.exposure && canEdit(role) && <button className="btn primary" onClick={compute} disabled={!!busy}>Compute exposure</button>}
              {d.exposure && (
                <div className="affected">
                  <h3 className="h-small">Affected deals by segment</h3>
                  {d.exposure.status === "valid" ? <SegmentBars e={d.exposure} /> : <p className="note-bad">Withdrawn: {d.exposure.invalid_reason}</p>}
                  <ul className="rows">
                    {d.exposure.deals.map((x: any) => (
                      <li key={x.external_id} className={x.decision === "include" && d.exposure.status === "valid" ? "hit" : ""}>
                        <span>{x.external_id} <small>{x.segment}</small></span><Pill status={x.decision} />
                      </li>
                    ))}
                  </ul>
                  <button className="btn ghost small" onClick={() => go({ page: "exposure" })}>Open deal exposure</button>
                </div>
              )}
              {d.skeptic?.checks?.length > 0 && (
                <details className="skeptic"><summary>Skeptic checks <Pill status={d.skeptic.verdict} /></summary>
                  <ul>{d.skeptic.checks.map((c: any) => <li key={c.name}><Pill status={c.status} label={c.name.replace("_", " ")} /> {c.detail}</li>)}</ul>
                </details>
              )}
              <button className="ask-box" onClick={() => setAsk(true)}>
                <span className="eyebrow">Ask PRISM</span>
                {d.classification === "material" ? `Which deals depend on the new ${d.plan} price?` : "What exactly changed, and where is the evidence?"}
              </button>
            </>
          )}
        </Panel>
      </div>
    </>
  );
}
