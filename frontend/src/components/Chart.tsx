import { useState } from "react";
import { money } from "../api";

/** Step chart of the stored price facts for one plan. A data table with the same values is one click away. */
export function PriceChart({ history, plan }: { history: any[]; plan: string }) {
  const [table, setTable] = useState(false);
  if (history.length < 1) return <p className="muted">No price facts recorded for this plan.</p>;
  const vals = history.map((h) => Number(h.monthly_amount));
  const max = Math.max(...vals, 1), min = Math.min(...vals, 0);
  const W = 640, H = 220, L = 60, R = 60, T = 44, B = 48;
  const x = (i: number) => (history.length === 1 ? W / 2 : L + (i * (W - L - R)) / (history.length - 1));
  const y = (v: number) => (max === min ? H / 2 : T + (1 - (v - min) / (max - min)) * (H - T - B));
  let path = `M ${x(0)} ${y(vals[0])}`;
  for (let i = 1; i < vals.length; i++) path += ` H ${(x(i - 1) + x(i)) / 2} V ${y(vals[i])} H ${x(i)}`;
  const cur = history[0].currency;
  return (
    <figure className="chart">
      <div className="canvas">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${plan} price per seat per month across ${history.length} captures: ${history.map((h) => money(h.currency, h.monthly_amount)).join(", ")}`}>
          <line x1={L - 20} x2={W - R + 20} y1={y(vals[vals.length - 1])} y2={y(vals[vals.length - 1])} stroke="var(--line-strong)" strokeDasharray="4 5" />
          <path d={path} fill="none" stroke="var(--series-1)" strokeWidth="3.5" strokeLinejoin="round" className="draw" />
          {history.map((h, i) => (
            <g key={h.fact_id} className={h.is_selected ? "pt sel" : "pt"}>
              <circle cx={x(i)} cy={y(vals[i])} r={h.is_selected ? 7 : 5.5} fill="var(--surface)" stroke="var(--series-1)" strokeWidth="2.5" />
              <text x={x(i)} y={y(vals[i]) - 16} textAnchor="middle" className="pt-val">{money(h.currency, h.monthly_amount)}</text>
              <text x={x(i)} y={H - 14} textAnchor="middle" className="pt-lab">{h.label}</text>
              <text x={x(i)} y={H - 30} textAnchor="middle" className="pt-date">{h.effective_date}</text>
            </g>
          ))}
        </svg>
      </div>
      <figcaption>
        <span>{cur} per seat per month, from stored captures</span>
        <button className="btn ghost small" aria-expanded={table} onClick={() => setTable(!table)}>{table ? "Hide" : "Show"} data table</button>
      </figcaption>
      {table && (
        <div className="table-wrap"><table>
          <caption className="sr">{plan} price history</caption>
          <thead><tr><th>Capture</th><th>Date</th><th>Listed price</th><th>Per month</th><th>Note</th></tr></thead>
          <tbody>{history.map((h) => (
            <tr key={h.fact_id}><td>v{h.version}</td><td>{h.effective_date}</td><td>{money(h.currency, h.amount)} / {h.billing_period}</td><td>{money(h.currency, h.monthly_amount)}</td><td>{h.label}</td></tr>
          ))}</tbody>
        </table></div>
      )}
    </figure>
  );
}

/** Exposure by segment as bars with a pattern per series; values come from the exposure record. */
export function SegmentBars({ e }: { e: any }) {
  const entries = Object.entries(e.by_segment as Record<string, string>);
  const total = Number(e.exposure_total) || 1;
  if (!entries.length) return <p className="muted">No applicable deals.</p>;
  return (
    <ul className="bars" aria-label="Exposure by segment">
      {entries.map(([seg, v], i) => (
        <li key={seg}>
          <span className="bar-label">{seg}</span>
          <span className="bar-track"><span className={`bar-fill pat-${i % 3}`} style={{ width: `${Math.max(4, (Number(v) / total) * 100)}%`, background: `var(--series-${(i % 5) + 1})` }} /></span>
          <span className="bar-val">{money(e.currency, v)}</span>
        </li>
      ))}
    </ul>
  );
}
