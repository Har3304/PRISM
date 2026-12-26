import { FormEvent, useState } from "react";
import { api, ApiError } from "./api";
import { AskEntry, AskPanel } from "./components/Ask";
import { Loading, Pill } from "./components/ui";
import { Runs, Review, Settings } from "./pages/Admin";
import { Briefing } from "./pages/Briefing";
import { Exposure } from "./pages/Exposure";
import { Presenter } from "./pages/Presenter";
import { Signals } from "./pages/Signals";
import { Sources } from "./pages/Sources";
import { Page, useApp } from "./state";
import { Studio } from "./theme/Studio";
import { PRESETS } from "./theme/tokens";

const NAV: Array<[Page, string]> = [["signals", "Market signals"], ["exposure", "Deal exposure"], ["briefing", "Sales briefing"], ["sources", "Sources"], ["runs", "Runs"], ["review", "Review"], ["settings", "Settings"]];

export function Logo() {
  return (
    <span className="brand">
      <svg viewBox="0 0 40 40" width="34" height="34" aria-hidden="true"><g fill="none" stroke="var(--accent)" strokeWidth="2.6" strokeLinejoin="round">
        <path d="M20 3 37 20 20 37 3 20z" /><path d="M20 11 29 20 20 29 11 20z" /><circle cx="20" cy="20" r="3" /></g></svg>
      PRISM
    </span>
  );
}

export function App() {
  const { me, booting, ws, toasts } = useApp();
  let body;
  if (booting) body = <main className="center"><Loading label="Restoring your session" /></main>;
  else if (!me) body = <Landing />;
  else if (!ws) body = <Pick />;
  else body = <Shell />;
  return (
    <>
      {body}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`}><span aria-hidden="true">{t.kind === "ok" ? "✓" : t.kind === "bad" ? "✕" : "i"}</span> {t.text}</div>)}
      </div>
    </>
  );
}

function Pick() {
  const { me, go, signOut, refreshMe, toast } = useApp();
  const [name, setName] = useState("");
  async function create(e: FormEvent) {
    e.preventDefault();
    try { await api("/api/workspaces", { body: { name } }); await refreshMe(); } catch (err) { toast(err instanceof ApiError ? err.message : "Failed", "bad"); }
  }
  return (
    <main className="center"><div className="panel narrow">
      <Logo /><h1>Choose a workspace</h1>
      {me!.workspaces.length === 0 && <p className="muted">You are not a member of any workspace yet.</p>}
      <ul className="rows pick">{me!.workspaces.map((w) => (
        <li key={w.id}><button className="row-btn" onClick={() => go({ wid: w.id, page: w.role === "sales" ? "present" : "signals", change: null })}><span><b>{w.name}</b><small>{w.role} · {w.mode}</small></span><span aria-hidden="true">→</span></button></li>))}</ul>
      {!me!.user.is_demo && <form className="stack tight" onSubmit={create}><label className="field"><span>New workspace (starts empty)</span><input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></label><button className="btn">Create workspace</button></form>}
      <button className="btn ghost" onClick={signOut}>Sign out</button>
    </div></main>
  );
}

function Shell() {
  const { me, ws, role, route, go, signOut, setStudio, studio, ask, setAsk, saved, draft, setDraft, persist } = useApp();
  const [log, setLog] = useState<AskEntry[]>([]);
  const sales = role === "sales";
  const page: Page = sales ? "present" : route.page;
  const cur = draft ?? saved;
  const view = { signals: <Signals />, exposure: <Exposure />, briefing: <Briefing />, sources: <Sources />, runs: <Runs />, review: <Review />, settings: <Settings />, present: <Presenter /> }[page];
  return (
    <div className="app" data-page={page}>
      <a className="skip" href="#main">Skip to content</a>
      <header className="top">
        <button className="brand-btn" onClick={() => go({ page: sales ? "present" : "signals" })} aria-label="PRISM home"><Logo /></button>
        {!sales && page !== "present" && (
          <nav aria-label="Main">
            {NAV.map(([p, label]) => <button key={p} className={page === p ? "on" : ""} aria-current={page === p ? "page" : undefined} onClick={() => go({ page: p })}>{label}</button>)}
          </nav>
        )}
        <div className="top-tools">
          {!sales && <button className="btn ghost" onClick={() => setAsk(true)} data-testid="open-ask">Ask</button>}
          {!sales && page !== "present" && <button className="btn ghost" onClick={() => go({ page: "present" })}>Present</button>}
          <label className="sr" htmlFor="theme-quick">Theme</label>
          <select id="theme-quick" className="theme-select" value={cur.preset} data-testid="theme-select"
            onChange={(e) => { const next = { ...saved, preset: e.target.value as typeof cur.preset }; setDraft(null); persist(next).catch(() => undefined); }}>
            {PRESETS.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button className="btn ghost icon" onClick={() => setStudio(true)} aria-label="Open appearance studio" title="Appearance studio" data-testid="open-studio"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeWidth="2" /><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" /></svg></button>
          <details className="menu">
            <summary aria-label="Workspace and account"><span className="avatar" aria-hidden="true">{me!.user.display_name.slice(0, 1).toUpperCase()}</span></summary>
            <div className="menu-pop">
              <p><b>{me!.user.display_name}</b><small>{me!.user.is_demo ? "Demo session" : me!.user.email}</small></p>
              <label className="field"><span>Workspace</span>
                <select value={ws!.id} onChange={(e) => { const w = me!.workspaces.find((x) => x.id === e.target.value)!; go({ wid: w.id, page: w.role === "sales" ? "present" : "signals", change: null, filter: "all" }); }} data-testid="ws-switch">
                  {me!.workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></label>
              <p><Pill status="active" label={`${ws!.mode} mode`} /> <span className="pill">{role}</span></p>
              <button className="btn ghost" onClick={signOut}>Sign out</button>
            </div>
          </details>
        </div>
      </header>
      <main id="main" tabIndex={-1}>{view}</main>
      <footer className="foot"><span>PRISM · {ws!.name}</span><span>{ws!.mode} mode · {PRESETS.find((p) => p.id === cur.preset)!.name}</span></footer>
      {ask && !sales && <AskPanel log={log} setLog={setLog} onClose={() => setAsk(false)} />}
      {studio && <Studio onClose={() => setStudio(false)} />}
    </div>
  );
}

function Landing() {
  const { signIn, setStudio, studio } = useApp();
  const [mode, setMode] = useState<"none" | "login" | "register">("none");
  const [f, setF] = useState({ email: "", password: "", display_name: "", workspace_name: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function run(fn: () => Promise<any>) {
    setBusy(true); setErr(null);
    try { const r = await fn(); signIn(r.token, r); } catch (e) { setErr(e instanceof ApiError ? e.message : "Something went wrong."); } finally { setBusy(false); }
  }
  const demo = () => run(() => api("/api/demo/session", { method: "POST" }));
  const submit = (e: FormEvent) => { e.preventDefault(); run(() => api(mode === "login" ? "/api/auth/login" : "/api/auth/register", { body: mode === "login" ? { email: f.email, password: f.password } : f })); };
  return (
    <main className="landing">
      <header className="top bare"><Logo /><button className="btn ghost icon" onClick={() => setStudio(true)} aria-label="Open appearance studio"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeWidth="2" /><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" /></svg></button></header>
      <div className="hero">
        <div className="eyebrow">Competitive intelligence</div>
        <h1>A competitor changed their pricing page. Does it change what sales should say?</h1>
        <p className="lede">PRISM separates real changes from page noise, shows which open deals reference the changed plan, and drafts a cited, expiring briefing for a person to approve. Exposure is shown as exposure, never as a predicted loss.</p>
        <p className="row-actions">
          <button className="btn primary big" onClick={demo} disabled={busy} data-testid="open-demo">Open the demo</button>
          <button className="btn big" onClick={() => setMode(mode === "login" ? "none" : "login")}>Sign in</button>
          <button className="btn ghost big" onClick={() => setMode(mode === "register" ? "none" : "register")}>Create a workspace</button>
        </p>
        <p className="muted small">The demo opens a private workspace with synthetic records. A workspace you create starts empty.</p>
        {err && <p className="note-bad" role="alert">{err}</p>}
        {mode !== "none" && (
          <form className="panel narrow stack tight" onSubmit={submit}>
            <h2>{mode === "login" ? "Sign in" : "Create a workspace"}</h2>
            {mode === "register" && <><label className="field"><span>Your name</span><input required maxLength={120} value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} autoComplete="name" /></label>
              <label className="field"><span>Workspace name</span><input required maxLength={120} value={f.workspace_name} onChange={(e) => setF({ ...f, workspace_name: e.target.value })} /></label></>}
            <label className="field"><span>Email</span><input type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} autoComplete="email" /></label>
            <label className="field"><span>Password{mode === "register" && " (10 characters or more)"}</span><input type="password" required minLength={mode === "register" ? 10 : 1} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} autoComplete={mode === "login" ? "current-password" : "new-password"} /></label>
            <button className="btn primary" disabled={busy}>{mode === "login" ? "Sign in" : "Create workspace"}</button>
          </form>
        )}
      </div>
      {studio && <Studio onClose={() => setStudio(false)} />}
    </main>
  );
}
