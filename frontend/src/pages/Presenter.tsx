import { api, ApiError, day, download } from "../api";
import { Empty, Eyebrow, Loading, Problem } from "../components/ui";
import { useApp, useData } from "../state";

/** Presentation mode. Reads only the presenter endpoint, which returns approved language and source dates - nothing else. */
export function Presenter() {
  const { ws, role, go, toast } = useApp();
  const base = `/api/w/${ws!.id}`;
  const r = useData<any>(`${base}/presenter/briefings`);
  const exportMd = (b: any) => api<string>(`${base}/presenter/briefings/${b.id}/export.md`, { raw: true })
    .then((t) => download(`briefing-${b.id.slice(0, 8)}.md`, t, "text/markdown"), (e) => toast(e instanceof ApiError ? e.message : "Export failed", "bad"));
  return (
    <div className="presenter">
      <div className="page-head">
        <div><Eyebrow>Presenter view · approved language only</Eyebrow><h1>Sales briefings</h1></div>
        {role !== "sales" && <button className="btn" onClick={() => go({ page: "briefing" })}>Exit presenter view</button>}
      </div>
      {r.error ? <Problem error={r.error} retry={r.reload} stale={r.stale} /> : !r.data ? <Loading /> : r.data.briefings.length === 0 ? (
        <Empty title="No approved briefings right now">{r.data.withdrawn_count > 0 ? `${r.data.withdrawn_count} earlier briefing(s) were withdrawn because their evidence changed or they expired.` : "Briefings appear here after a reviewer approves them."}</Empty>
      ) : r.data.briefings.map((b: any) => (
        <article key={b.id} className="sheet big" data-testid="presenter-briefing">
          <Eyebrow>{b.competitor} · {b.plan}</Eyebrow>
          <h2>{b.title}</h2>
          <ol className="points">{b.statements.map((s: any, i: number) => (
            <li key={i}><p>{s.text}</p><small>Source: {s.sources.map((x: string[]) => `${x[0]}, dated ${x[1]}`).join("; ")}</small></li>))}</ol>
          <p className="muted small">Approved {day(b.approved_at)} · valid until {day(b.expires_at)} · <button className="btn ghost small" onClick={() => exportMd(b)}>Download</button></p>
        </article>
      ))}
    </div>
  );
}
