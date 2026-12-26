import { useState } from "react";
import { api, money, when } from "../api";
import { canEdit, PageHead, useAct } from "../components/common";
import { Empty, Field, Loading, Panel, Pill, Problem } from "../components/ui";
import { useApp, useData } from "../state";

export function Runs() {
  const { ws, role, setActiveRun, go } = useApp();
  const base = `/api/w/${ws!.id}`;
  const runs = useData<any[]>(`${base}/runs`);
  const [open, setOpen] = useState<string | null>(null);
  const rid = open ?? runs.data?.[0]?.id ?? null;
  const trace = useData<any>(rid ? `${base}/runs/${rid}/trace` : null);
  const { act, busy } = useAct();
  const r = trace.data?.run;
  return (
    <>
      <PageHead title="Saved runs" />
      {runs.error && <Problem error={runs.error} retry={runs.reload} stale={runs.stale} />}
      <div className="layout rev">
        <Panel title="Runs">
          {!runs.data ? <Loading /> : runs.data.length === 0 ? <Empty title="No runs yet">A run is recorded each time captures are analysed or a question is asked.</Empty> : (
            <ul className="rows pick">{runs.data.map((x) => (
              <li key={x.id}><button className={`row-btn ${x.id === rid ? "on" : ""}`} onClick={() => setOpen(x.id)}>
                <span><b>{x.kind === "ask" ? "Question" : "Analysis"}</b><small>{when(x.created_at)} · {x.mode}{x.kind === "ask" ? ` · ${x.params.question}` : ` · ${x.steps_done}/${x.steps_total} steps`}</small></span><Pill status={x.status} /></button></li>))}</ul>
          )}
        </Panel>
        <Panel title="Trace" aside={r && <Pill status={r.status} />}>
          {!r ? (trace.loading ? <Loading /> : <Empty title="Select a run" />) : (
            <>
              <p className="muted small">Run {r.id.slice(0, 8)} · mode {r.mode}{r.error ? ` · ${r.error}` : ""}. Each line is a recorded decision with its tool, sanitized inputs, result, evidence, duration and cost. No hidden reasoning is stored.</p>
              {canEdit(role) && ["paused", "interrupted", "failed"].includes(r.status) && <p className="row-actions">
                <button className="btn primary small" disabled={!!busy} onClick={() => act("resume", () => api(`${base}/runs/${r.id}/resume`, { method: "POST" }), "Run resumed from its last checkpoint.")}>Resume from checkpoint</button>
                <button className="btn small" disabled={!!busy} onClick={() => act("cancel", () => api(`${base}/runs/${r.id}/cancel`, { method: "POST" }), "Run cancelled.")}>Cancel</button>
                <button className="btn ghost small" onClick={() => { setActiveRun(r.id); go({ page: "signals" }); }}>Step through</button></p>}
              <ol className="trace full">{trace.data.events.map((e: any) => (
                <li key={e.seq}>
                  <div className="trace-head"><span className="seq">#{e.seq}</span><span className="role">{e.role}</span>{e.tool && <code>{e.tool}</code>}<Pill status={e.origin} label={e.origin === "deterministic" ? "rule" : e.origin === "replay" ? "scripted replay" : e.origin} />
                    <span className="muted small">{e.duration_ms} ms · cost {e.cost == null ? (e.origin === "deterministic" ? "none" : "unknown") : `USD ${e.cost}`}</span></div>
                  <p>{e.decision}</p>
                  {(Object.keys(e.params).length > 0 || Object.keys(e.result).length > 0) && <details><summary>Inputs and result</summary><pre>{JSON.stringify({ params: e.params, result: e.result, evidence: e.evidence }, null, 2)}</pre></details>}
                </li>))}</ol>
            </>
          )}
        </Panel>
      </div>
    </>
  );
}

export function Review() {
  const { ws, role, go } = useApp();
  const base = `/api/w/${ws!.id}`;
  const h = useData<any>(`${base}/history`);
  const actions = useData<any[]>(`${base}/actions`);
  const cards = useData<any[]>(`${base}/cards`);
  const m = useData<any>(`${base}/metrics`);
  const { act, busy } = useAct();
  const pending = (actions.data ?? []).filter((a) => a.status === "pending");
  return (
    <>
      <PageHead title="Review history" />
      {h.error && <Problem error={h.error} retry={h.reload} stale={h.stale} />}
      <div className="layout">
        <div className="stack">
          <Panel title="Proposed actions" aside={<span className="pill">{pending.length} waiting</span>}>
            {pending.length === 0 ? <Empty title="Nothing waiting">In assisted mode, PRISM proposes internal steps here with a preview. Nothing is applied until you say so.</Empty> : (
              <ul className="rows">{pending.map((a) => (
                <li key={a.id} className="col"><span><b>{a.action === "draft_card" ? "Compute exposure and draft a briefing" : "Compute exposure"}</b> <Pill status={a.origin === "rule" ? "deterministic" : a.origin} label={`proposed by ${a.origin}`} /></span>
                  <span className="muted small">Would save {money(a.preview.currency, a.preview.exposure_total)} across {a.preview.applicable_count} deal(s). Added: {a.preview.diff.added.join(", ") || "none"}; removed: {a.preview.diff.removed.join(", ") || "none"}.</span>
                  {canEdit(role) && <span className="row-actions"><button className="btn primary small" disabled={!!busy} onClick={() => act("ap", () => api(`${base}/actions/${a.id}/apply`, { method: "POST" }), "Applied.")}>Apply</button>
                    <button className="btn ghost small" disabled={!!busy} onClick={() => act("ds", () => api(`${base}/actions/${a.id}/dismiss`, { method: "POST" }), "Dismissed.")}>Dismiss</button>
                    <button className="btn ghost small" onClick={() => go({ page: "signals", change: a.change_id })}>Open change</button></span>}</li>))}</ul>
            )}
          </Panel>
          <Panel title="Cards">
            {!cards.data ? <Loading /> : cards.data.length === 0 ? <Empty title="No cards yet" /> : (
              <div className="table-wrap"><table><thead><tr><th>Card</th><th>Status</th><th>Review due</th><th>Expires</th></tr></thead>
                <tbody>{cards.data.map((c) => <tr key={c.id}><td><button className="linkish" onClick={() => go({ page: "briefing", change: c.change_id })}>{c.title}</button>{c.invalid_reason && <small>{c.invalid_reason}</small>}</td>
                  <td><Pill status={c.status} /></td><td>{c.review_deadline?.slice(0, 10)}</td><td>{c.expires_at?.slice(0, 10)}</td></tr>)}</tbody></table></div>
            )}
          </Panel>
          <Panel title="Activity log">
            {!h.data ? <Loading /> : h.data.audit.length === 0 ? <Empty title="No activity yet" /> : (
              <div className="table-wrap tall"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Subject</th></tr></thead>
                <tbody>{h.data.audit.map((a: any) => <tr key={a.id}><td>{when(a.ts)}</td><td>{a.actor} <small>{a.actor_kind}</small></td><td>{a.action}</td><td><code>{a.subject.slice(0, 22)}</code></td></tr>)}</tbody></table></div>
            )}
          </Panel>
        </div>
        <Panel className="inspector" title="This workspace">
          {m.data ? <dl className="dl">
            <dt>Captures that differed</dt><dd>{m.data.captures_with_any_difference}</dd>
            <dt>Material changes</dt><dd>{m.data.material_changes}</dd>
            <dt>Cosmetic changes not alerted</dt><dd>{m.data.cosmetic_changes_suppressed}</dd>
            <dt>Briefings live</dt><dd>{m.data.briefings_live}</dd>
            <dt>Briefings withdrawn</dt><dd>{m.data.briefings_withdrawn}</dd>
          </dl> : <Loading />}
          <p className="muted small">Counted on request from this workspace's stored records. These are not benchmark results.</p>
          <h3 className="h-small">Approvals</h3>
          {h.data?.approvals.length ? <ul className="rows">{h.data.approvals.slice(0, 8).map((a: any) => <li key={a.id}><span>{when(a.created_at)} <small>{a.reviewer_name ? `by ${a.reviewer_name}` : `requested by ${a.requested_by_name}`} {a.note}</small></span><Pill status={a.status} /></li>)}</ul> : <p className="muted">None yet.</p>}
        </Panel>
      </div>
    </>
  );
}

const MODES: Array<[string, string, string]> = [
  ["offline", "Offline", "Rules and arithmetic only. PRISM makes no external requests: no fetching, no model calls."],
  ["assisted", "Assisted", "PRISM may fetch allowlisted sources and proposes steps with a preview. You apply them."],
  ["bounded", "Bounded automation", "Allowlisted internal, reversible steps (compute exposure, draft a card) run on their own. Approval is always human."],
];

export function Settings() {
  const { ws, role, refreshMe } = useApp();
  const base = `/api/w/${ws!.id}`;
  const o = useData<any>(`${base}/overview`);
  const members = useData<any[]>(role === "admin" ? `${base}/members` : null);
  const { act, busy } = useAct();
  const [invite, setInvite] = useState({ email: "", role: "reviewer" });
  const [hosts, setHosts] = useState<string | null>(null);
  if (o.error && !o.data) return <><PageHead title="Settings" /><Problem error={o.error} retry={o.reload} /></>;
  if (!o.data) return <><PageHead title="Settings" /><Loading /></>;
  const w = o.data.workspace, pol = w.policy, llm = o.data.llm, admin = role === "admin";
  const patch = (body: any, msg: string) => act("set", async () => { await api(`${base}/settings`, { method: "PATCH", body }); await refreshMe(); }, msg);
  return (
    <>
      <PageHead title="Settings" />
      <div className="layout">
        <div className="stack">
          <Panel title="Operating mode" aside={<Pill status="active" label={w.mode} />}>
            <div className="modes" role="radiogroup" aria-label="Operating mode">
              {MODES.map(([id, name, text]) => (
                <button key={id} role="radio" aria-checked={w.mode === id} disabled={!admin || !!busy} className={`mode ${w.mode === id ? "on" : ""}`} data-testid={`mode-${id}`}
                  onClick={() => w.mode !== id && patch({ mode: id }, `Mode set to ${name}. Validated work was kept and pending actions were rechecked.`)}>
                  <b>{name}</b><span>{text}</span></button>))}
            </div>
            <h3 className="h-small">Model provider</h3>
            <p><Pill status={llm.configured ? "active" : "warn"} label={llm.configured ? `configured: ${llm.provider}` : "not available"} /> {llm.reason}.
              {llm.configured && ` Model ${llm.model}; price ${llm.price_known ? "configured" : "unknown, so cost is reported as unknown"}.`}{" "}
              {!llm.configured && "Ask falls back to the offline rule planner and says so."} Keys are read from the server's environment and never sent to the browser.</p>
            <label className="check"><input type="checkbox" checked={pol.allow_model_data_sharing} disabled={!admin || !!busy}
              onChange={(e) => patch({ policy: { allow_model_data_sharing: e.target.checked } }, "Policy saved.")} /> Authorise sending workspace records (deal ids, values, plan names) to the configured model</label>
          </Panel>
          <Panel title="Policy">
            <div className="form-grid three">
              {[["card_ttl_days", "Card expires after (days)"], ["review_deadline_days", "Review due within (days)"], ["approval_ttl_hours", "Approval request valid for (hours)"]].map(([k, label]) => (
                <Field key={k} label={label}><input type="number" min={1} defaultValue={pol[k]} disabled={!admin} onBlur={(e) => Number(e.target.value) !== pol[k] && patch({ policy: { [k]: Number(e.target.value) } }, "Policy saved.")} /></Field>))}
            </div>
            <label className="check"><input type="checkbox" checked={!pol.allow_self_approval} disabled={!admin || !!busy} onChange={(e) => patch({ policy: { allow_self_approval: !e.target.checked } }, "Policy saved.")} /> Require a second person to approve a card</label>
            <fieldset className="assume"><legend>Bounded automation may</legend>
              {[["compute_exposure", "Recompute exposure"], ["draft_card", "Draft a briefing card"]].map(([k, label]) => (
                <label key={k} className="check"><input type="checkbox" checked={pol.automation_allowlist.includes(k)} disabled={!admin || !!busy}
                  onChange={(e) => patch({ policy: { automation_allowlist: e.target.checked ? [...pol.automation_allowlist, k] : pol.automation_allowlist.filter((x: string) => x !== k) } }, "Policy saved.")} /> {label}</label>))}
              <label className="check"><input type="checkbox" checked={false} disabled /> Approve or publish a card <small>(never automated)</small></label>
            </fieldset>
            <Field label="Authorised hosts for fetching" hint="One host per line, e.g. example.com. Only add sources you are licensed to collect; robots.txt and a minimum interval are enforced.">
              <textarea rows={2} disabled={!admin} value={hosts ?? pol.fetch_allow_hosts.join("\n")} onChange={(e) => setHosts(e.target.value)}
                onBlur={() => hosts !== null && patch({ policy: { fetch_allow_hosts: hosts.split(/\s+/).filter(Boolean) } }, "Allowlist saved.")} /></Field>
          </Panel>
        </div>
        <Panel className="inspector" title="Workspace">
          <dl className="dl"><dt>Name</dt><dd>{w.name}</dd><dt>Type</dt><dd>{w.kind === "demo" ? "Demo (synthetic records, isolated)" : "Customer workspace"}</dd><dt>Your role</dt><dd>{role}</dd><dt>Currency</dt><dd>{w.currency}</dd></dl>
          {admin && members.data && <>
            <h3 className="h-small">Members</h3>
            <ul className="rows">{members.data.map((x) => <li key={x.user_id}><span>{x.display_name} <small>{x.email}</small></span><span className="pill">{x.role}</span></li>)}</ul>
            <form className="stack tight" onSubmit={(e) => { e.preventDefault(); act("inv", () => api(`${base}/members`, { body: invite }), "Member added.").then(() => setInvite({ ...invite, email: "" })); }}>
              <Field label="Add an existing account by email"><input type="email" required value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} /></Field>
              <Field label="Role"><select value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}><option value="analyst">Analyst - edits and drafts</option><option value="reviewer">Reviewer - approves</option><option value="sales">Sales - presenter view only</option><option value="admin">Admin</option></select></Field>
              <button className="btn" disabled={!!busy}>Add member</button></form></>}
          {w.kind === "demo" && admin && <p><button className="btn" onClick={() => act("reset", () => api(`${base}/demo/reset`, { method: "POST" }), "Demo reset to its starting state.")} disabled={!!busy}>Reset demo data</button></p>}
        </Panel>
      </div>
    </>
  );
}
