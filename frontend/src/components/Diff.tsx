/** Split-page diff: the before and after passages of a change, side by side, from the stored captures. */
export function SplitDiff({ d }: { d: any }) {
  const hunks: any[] = d.diff ?? [];
  if (!hunks.length) {
    return (
      <div className="diff" role="group" aria-label="Before and after passages">
        <div className="diff-col"><h3>Before <small>capture v{d.from_version ?? "–"}</small></h3><p className="passage del">{d.before_passage ?? "(not listed)"}</p></div>
        <div className="diff-col"><h3>After <small>capture v{d.to_version}</small></h3><p className="passage add">{d.after_passage ?? "(not listed)"}</p></div>
      </div>
    );
  }
  const keyText = [d.before_passage, d.after_passage];
  return (
    <div className="diff" role="group" aria-label="Before and after passages">
      <div className="diff-col">
        <h3>Before <small>capture v{d.from_version}</small></h3>
        {hunks.map((h, i) => (
          <div key={i} className="hunk">
            {h.region === "noise" && <span className="tag">navigation / boilerplate</span>}
            {h.before.length ? h.before.map((p: any) => <p key={p.i} className={`passage del ${keyText.includes(p.text) ? "key" : ""}`}><span aria-hidden="true">− </span><span className="sr">Removed: </span>{p.text}</p>) : <p className="passage none">(nothing here before)</p>}
          </div>
        ))}
      </div>
      <div className="diff-col">
        <h3>After <small>capture v{d.to_version}</small></h3>
        {hunks.map((h, i) => (
          <div key={i} className="hunk">
            {h.region === "noise" && <span className="tag">navigation / boilerplate</span>}
            {h.after.length ? h.after.map((p: any) => <p key={p.i} className={`passage add ${keyText.includes(p.text) ? "key" : ""}`}><span aria-hidden="true">+ </span><span className="sr">Added: </span>{p.text}</p>) : <p className="passage none">(removed)</p>}
          </div>
        ))}
      </div>
    </div>
  );
}
