import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, getToken, setToken } from "./api";
import { applyAppearance, effective, loadLocal, saveLocal } from "./theme/apply";
import { Appearance } from "./theme/tokens";

export type Page = "signals" | "exposure" | "briefing" | "sources" | "runs" | "review" | "settings" | "present";
export const PAGES: Page[] = ["signals", "exposure", "briefing", "sources", "runs", "review", "settings", "present"];

export interface Workspace { id: string; name: string; kind: "fresh" | "demo"; mode: string; role: string; appearance: unknown }
export interface Me { user: { id: string; email: string; display_name: string; is_demo: boolean }; appearance: unknown; workspaces: Workspace[] }
interface Toast { id: number; text: string; kind: "ok" | "bad" | "info" }

interface Route { wid: string | null; page: Page; change: string | null; filter: string }
function readRoute(): Route {
  const m = /^\/w\/([a-f0-9]{32})(?:\/([a-z]+))?/.exec(location.pathname);
  const q = new URLSearchParams(location.search);
  const page = (m?.[2] && (PAGES as string[]).includes(m[2]) ? m[2] : "signals") as Page;
  return { wid: m?.[1] ?? null, page, change: q.get("change"), filter: q.get("show") ?? "all" };
}

interface App {
  me: Me | null; booting: boolean; ws: Workspace | null; role: string; route: Route;
  go: (patch: Partial<Route>, replace?: boolean) => void;
  signIn: (token: string, me: Me) => void; signOut: () => void; refreshMe: () => Promise<void>;
  tick: number; bump: () => void;
  toasts: Toast[]; toast: (text: string, kind?: Toast["kind"]) => void;
  saved: Appearance; savedSource: string; draft: Appearance | null; setDraft: (a: Appearance | null) => void;
  persist: (a: Appearance | null) => Promise<void>;
  studio: boolean; setStudio: (v: boolean) => void; ask: boolean; setAsk: (v: boolean) => void;
  activeRun: string | null; setActiveRun: (id: string | null) => void;
  shown: string | null; setShown: (id: string | null) => void;
}
const Ctx = createContext<App | null>(null);
export const useApp = () => useContext(Ctx)!;

export function AppProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [booting, setBooting] = useState(!!getToken());
  const [route, setRoute] = useState<Route>(readRoute);
  const [tick, setTick] = useState(0);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [draft, setDraft] = useState<Appearance | null>(null);
  const [local, setLocal] = useState<Appearance | null>(loadLocal);
  const [studio, setStudio] = useState(false);
  const [ask, setAsk] = useState(false);
  const [activeRun, setActiveRun] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const nextToast = useRef(1);

  useEffect(() => {
    const onPop = () => setRoute(readRoute());
    addEventListener("popstate", onPop);
    return () => removeEventListener("popstate", onPop);
  }, []);

  const go = useCallback((patch: Partial<Route>, replace = false) => {
    setRoute((r) => {
      const n = { ...r, ...patch };
      const q = new URLSearchParams();
      if (n.change) q.set("change", n.change);
      if (n.filter && n.filter !== "all") q.set("show", n.filter);
      const url = (n.wid ? `/w/${n.wid}/${n.page}` : "/") + (q.toString() ? `?${q}` : "");
      if (url !== location.pathname + location.search) history[replace ? "replaceState" : "pushState"](null, "", url);
      return n;
    });
  }, []);

  const refreshMe = useCallback(async () => {
    try { setMe(await api<Me>("/api/me")); }
    catch (e) { if (e instanceof ApiError && e.status === 401) { setToken(null); setMe(null); } }
  }, []);
  useEffect(() => { if (getToken()) refreshMe().finally(() => setBooting(false)); }, [refreshMe]);

  const signIn = useCallback((token: string, m: Me) => {
    setToken(token); setMe(m); clearSeen();
    // a new session starts from this account's saved choice, not from the previous user's local copy
    const parsed = effective(m.appearance, null);
    const mine = parsed.source === "personal" ? parsed.value : null;
    saveLocal(mine); setLocal(mine);
    const first = m.workspaces[0];
    if (first) go({ wid: first.id, page: first.role === "sales" ? "present" : "signals", change: null, filter: "all" });
  }, [go]);
  const signOut = useCallback(() => {
    api("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    setToken(null); setMe(null); setDraft(null); clearSeen(); go({ wid: null, page: "signals", change: null }, true);
  }, [go]);

  const ws = useMemo(() => me?.workspaces.find((w) => w.id === route.wid) ?? null, [me, route.wid]);
  const { value: saved, source: savedSource } = useMemo(() => effective(local ?? me?.appearance, ws?.appearance), [local, me, ws]);

  // The only place the theme is written. A draft (temporary preview) is applied but never cached.
  useEffect(() => { applyAppearance(draft ?? saved, !draft); }, [draft, saved]);
  useEffect(() => {
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const on = () => applyAppearance(draft ?? saved, !draft);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [draft, saved]);

  const persist = useCallback(async (a: Appearance | null) => {
    saveLocal(a); setLocal(a); setDraft(null);
    if (getToken()) {
      await api("/api/me/appearance", { method: "PUT", body: a });
      setMe((m) => (m ? { ...m, appearance: a } : m));
    }
  }, []);

  const toast = useCallback((text: string, kind: Toast["kind"] = "info") => {
    const id = nextToast.current++;
    setToasts((t) => [...t.slice(-3), { id, text, kind }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "bad" ? 9000 : 5000);
  }, []);
  const bump = useCallback(() => setTick((t) => t + 1), []);

  const value: App = { me, booting, ws, role: ws?.role ?? "", route, go, signIn, signOut, refreshMe, tick, bump, toasts, toast, saved, savedSource, draft, setDraft,
    persist, studio, setStudio, ask, setAsk, activeRun, setActiveRun, shown, setShown };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** Load data for a view. Keeps the previous data on screen while reloading (no flicker) and marks it stale on failure. */
const seen = new Map<string, unknown>(); // last good response per path: lets a view repaint instantly when you come back to it
export const clearSeen = () => seen.clear();

export function useData<T = any>(path: string | null, extra: unknown[] = []) {
  const { tick } = useApp();
  const [state, setState] = useState<{ data: T | null; error: ApiError | null; loading: boolean; stale: boolean; path: string | null }>(
    () => ({ data: path ? ((seen.get(path) as T) ?? null) : null, error: null, loading: !!path, stale: false, path: path && seen.has(path) ? path : null }));
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!path) { setState({ data: null, error: null, loading: false, stale: false, path: null }); return; }
    let live = true;
    setState((s) => (s.path === path ? { ...s, loading: true } : { data: (seen.get(path) as T) ?? null, error: null, loading: true, stale: false, path }));
    api<T>(path).then(
      (data) => { seen.set(path, data); if (live) setState({ data, error: null, loading: false, stale: false, path }); },
      (error) => live && setState((s) => ({ data: s.path === path ? s.data : null, error, loading: false, stale: s.path === path && s.data !== null, path })),
    );
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, tick, n, ...extra]);
  return { ...state, reload: () => setN((x) => x + 1) };
}
