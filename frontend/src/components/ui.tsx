import { ReactNode, useEffect, useRef } from "react";
import { ApiError, OFFLINE } from "../api";

const GLYPH: Record<string, string> = {
  material: "▲", cosmetic: "○", valid: "✓", approved: "✓", active: "✓", pass: "✓", succeeded: "✓", verified: "✓", include: "✓", applied: "✓", processed: "✓",
  invalid: "✕", invalidated: "✕", rejected: "✕", failed: "✕", fail: "✕", retracted: "✕", exclude: "–", cancelled: "✕", challenged: "!",
  pending: "◷", pending_review: "◷", paused: "❙❙", running: "▶", queued: "◷", staged: "◷", interrupted: "!", warn: "!", superseded: "↺", duplicate: "≡",
  draft: "✎", expired: "⌛", deterministic: "ƒ", replay: "⟲", model: "✦", human: "☺", preview: "◌", dismissed: "–", unanswered: "?", corrected: "✎", reverted: "↺",
};
const TONE: Record<string, string> = {
  material: "accent", valid: "ok", approved: "ok", active: "ok", pass: "ok", succeeded: "ok", verified: "ok", include: "ok", applied: "ok", processed: "ok",
  invalid: "bad", invalidated: "bad", rejected: "bad", failed: "bad", fail: "bad", retracted: "bad", cancelled: "bad", challenged: "warn",
  pending: "warn", pending_review: "warn", paused: "warn", interrupted: "warn", warn: "warn", expired: "warn", superseded: "warn", staged: "warn",
};

/** Status with an icon and a word, so meaning never depends on colour alone. */
export function Pill({ status, label }: { status: string; label?: string }) {
  return (
    <span className={`pill tone-${TONE[status] ?? "plain"}`} data-status={status}>
      <span aria-hidden="true">{GLYPH[status] ?? "•"}</span> {label ?? status.replace(/_/g, " ")}
    </span>
  );
}

export function Panel({ title, aside, children, className = "", id, label }: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string; id?: string; label?: string }) {
  return (
    <section className={`panel ${className}`} id={id} aria-label={label ?? (typeof title === "string" ? title : undefined)}>
      {(title || aside) && <div className="panel-head">{title && <h2>{title}</h2>}{aside}</div>}
      {children}
    </section>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return <div className="empty"><strong>{title}</strong>{children && <p>{children}</p>}{action}</div>;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return <div className="skeleton" role="status" aria-live="polite"><span className="sr">{label}…</span><i /><i /><i /></div>;
}

/** One component for the failure states: offline, denied, missing, anything else. Always offers the next step. */
export function Problem({ error, retry, stale }: { error: ApiError; retry?: () => void; stale?: boolean }) {
  const kind = error.status === OFFLINE ? "offline" : error.status === 403 ? "denied" : error.status === 404 ? "missing" : "error";
  const title = { offline: "Server unreachable", denied: "You don't have access to this", missing: "Not found", error: "This didn't load" }[kind];
  return (
    <div className={`problem ${stale ? "stale" : ""}`} role="alert" data-kind={kind}>
      <strong>{stale ? "Showing the last loaded data" : title}</strong>
      <p>{kind === "denied" ? `${error.message}. Ask a workspace admin if you need this.` : error.message}</p>
      {retry && kind !== "denied" && <button className="btn" onClick={retry}>Retry</button>}
    </div>
  );
}

export function Dialog({ title, onClose, children, side = false, wide = false }: { title: string; onClose: () => void; children: ReactNode; side?: boolean; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const el = ref.current!;
    const focusables = () => Array.from(el.querySelectorAll<HTMLElement>('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')).filter((x) => !x.hasAttribute("disabled"));
    (focusables()[0] ?? el).focus();
    // Listen on the document: focus can fall back to <body> (for example when the focused button becomes disabled),
    // and Escape and Tab must keep working for keyboard users when that happens.
    const onKey = (e: KeyboardEvent) => {
      if (el.parentElement?.nextElementSibling?.classList.contains("scrim")) return; // a dialog opened on top of this one handles keys
      if (e.key === "Escape") { e.stopPropagation(); onClose(); }
      if (e.key === "Tab") {
        const f = focusables();
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        const inside = el.contains(document.activeElement);
        if (!inside) { e.preventDefault(); (e.shiftKey ? last : first).focus(); }
        else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); prev?.focus?.(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div className={`scrim ${side ? "side" : ""}`} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={`dialog ${side ? "drawer" : ""} ${wide ? "wide" : ""}`} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}>
        <div className="dialog-head"><h2>{title}</h2><button className="btn ghost icon" onClick={onClose} aria-label={`Close ${title}`}>✕</button></div>
        <div className="dialog-body">{children}</div>
      </div>
    </div>
  );
}

export function Eyebrow({ children }: { children: ReactNode }) { return <div className="eyebrow">{children}</div>; }

export function Kpis({ items }: { items: Array<{ value: ReactNode; label: string; hint?: string; k: string }> }) {
  return (
    <section className="kpis" aria-label="Key figures for the selected change">
      {items.map((it) => (
        <div key={it.k} className="kpi">
          <strong key={String(it.value)} className="kpi-value" data-testid={`kpi-${it.k}`}>{it.value}</strong>
          <span><span className="kpi-label">{it.label}</span>{it.hint && <small>{it.hint}</small>}</span>
        </div>
      ))}
    </section>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}
