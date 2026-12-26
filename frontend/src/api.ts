// Typed API client. The token lives in sessionStorage (cleared when the tab closes).

export class ApiError extends Error {
  constructor(public status: number, message: string, public errors?: Array<{ field: string; message: string }>) { super(message); }
}
export const OFFLINE = 0;

let token: string | null = sessionStorage.getItem("prism.token");
export const getToken = () => token;
export function setToken(t: string | null) {
  token = t;
  if (t) sessionStorage.setItem("prism.token", t); else sessionStorage.removeItem("prism.token");
}

export async function api<T = any>(path: string, init: { method?: string; body?: unknown; headers?: Record<string, string>; raw?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers ?? {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  let resp: Response;
  try {
    resp = await fetch(path, { method: init.method ?? (init.body !== undefined ? "POST" : "GET"), headers, body: init.body !== undefined ? JSON.stringify(init.body) : undefined });
  } catch {
    throw new ApiError(OFFLINE, "Can't reach the PRISM server. Check that it is running, then retry.");
  }
  if (resp.status === 204) return undefined as T;
  if (init.raw && resp.ok) return (await resp.text()) as T;
  const type = resp.headers.get("content-type") ?? "";
  const data = type.includes("json") ? await resp.json() : await resp.text();
  if (!resp.ok) {
    const detail = typeof data === "object" && data ? (data as any).detail : String(data).slice(0, 200);
    const errors = typeof data === "object" && data ? (data as any).errors : undefined;
    throw new ApiError(resp.status, errors?.length ? `${detail}: ${errors.map((e: any) => `${e.field} ${e.message}`).join("; ")}` : String(detail || `Request failed (${resp.status})`), errors);
  }
  return data as T;
}

export interface RunEvent { seq: number; ts: string; role: string; type: string; origin: string; tool: string | null; decision: string; params: any; result: any; evidence: any[]; duration_ms: number; cost: string | null }

/** Stream run events over fetch (EventSource cannot send the auth header). Reconnects from the last sequence number
 *  and drops anything already seen, so a dropped connection never duplicates or loses an event. */
export async function streamRun(wid: string, runId: string, onEvent: (e: RunEvent) => void, onStatus: (run: any) => void, signal: AbortSignal): Promise<void> {
  let last = 0, attempts = 0;
  while (!signal.aborted) {
    try {
      const resp = await fetch(`/api/w/${wid}/runs/${runId}/events?after=${last}`, { headers: { Authorization: `Bearer ${token}` }, signal });
      if (!resp.ok || !resp.body) throw new ApiError(resp.status, "stream unavailable");
      attempts = 0;
      const reader = resp.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i: number;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const block = buf.slice(0, i); buf = buf.slice(i + 2);
          const f: Record<string, string> = {};
          for (const line of block.split("\n")) { const j = line.indexOf(": "); if (j > 0) f[line.slice(0, j)] = line.slice(j + 2); }
          if (f.event === "step" && f.data) { const e = JSON.parse(f.data) as RunEvent; if (e.seq > last) { last = e.seq; onEvent(e); } }
          if (f.event === "status" && f.data) { onStatus(JSON.parse(f.data)); return; }
        }
      }
    } catch (err) {
      if (signal.aborted) return;
      if (err instanceof ApiError && (err.status === 404 || err.status === 403 || err.status === 401)) return;
      if (++attempts > 5) return;
      await new Promise((r) => setTimeout(r, Math.min(500 * attempts, 3000)));
    }
  }
}

export function download(filename: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ---- presentation helpers: rounding happens here, never in the service ----
export function money(currency: string, amount: string | null | undefined): string {
  if (amount == null) return "-";
  const n = Number(amount);
  if (!Number.isFinite(n)) return `${currency} ${amount}`;
  try { return new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 2, minimumFractionDigits: Number.isInteger(n) ? 0 : 2 }).format(n); }
  catch { return `${currency} ${n.toLocaleString("en-US")}`; }
}
export function pct(value: string | null | undefined): string {
  if (value == null) return "n/a";
  const n = Number(value);
  const r = Math.round(n * 100) / 100;
  return `${r > 0 ? "+" : ""}${r}%`;
}
export function when(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
export const day = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "-");
