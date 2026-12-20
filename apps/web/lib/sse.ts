/**
 * Resilient SSE client built on fetch, so it can send the Last-Event-ID header on reconnect and
 * validate each event against the versioned contract. Reconnects with backoff until the server
 * sends `event: end` or the caller aborts.
 *
 * The server writes a keepalive comment every 15 s, so a connection that delivers nothing for
 * `idleTimeoutMs` is treated as dead (for example a half-open socket after a laptop wakes from
 * sleep): the attempt is aborted and the stream resumes from the last event with Last-Event-ID.
 */
import { WorkflowEvent } from "@ssquare/contracts";

export type SseFrame = { id?: string; event?: string; data: string };

export function parseSse(buffer: string): { frames: SseFrame[]; rest: string } {
  const frames: SseFrame[] = [];
  const parts = buffer.split(/\r?\n\r?\n/);
  const rest = parts.pop() ?? "";
  for (const block of parts) {
    const f: SseFrame = { data: "" };
    const data: string[] = [];
    let hasField = false;
    for (const line of block.split(/\r?\n/)) {
      if (!line || line.startsWith(":")) continue;
      const i = line.indexOf(":");
      const field = i === -1 ? line : line.slice(0, i);
      const value = i === -1 ? "" : line.slice(i + 1).replace(/^ /, "");
      hasField = true;
      if (field === "id") f.id = value;
      else if (field === "event") f.event = value;
      else if (field === "data") data.push(value);
    }
    if (hasField) {
      f.data = data.join("\n");
      frames.push(f);
    }
  }
  return { frames, rest };
}

export type StreamCallbacks = {
  onEvent: (ev: WorkflowEvent) => void;
  onStatus?: (s: "connecting" | "open" | "reconnecting" | "closed") => void;
  onInvalid?: (raw: string) => void;
};

export function abortableDelay(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.resolve();
  return new Promise((resolve) => {
    const onAbort = () => {
      clearTimeout(timer);
      resolve();
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

export const DEFAULT_IDLE_TIMEOUT_MS = 45_000;

export async function streamRunEvents(
  runId: string,
  cb: StreamCallbacks,
  opts: {
    lastEventId?: string;
    signal: AbortSignal;
    fetchImpl?: typeof fetch;
    maxRetries?: number;
    baseDelayMs?: number;
    idleTimeoutMs?: number;
  },
): Promise<void> {
  const f = opts.fetchImpl ?? fetch;
  const idleMs = opts.idleTimeoutMs ?? DEFAULT_IDLE_TIMEOUT_MS;
  let last = opts.lastEventId;
  let attempt = 0;
  const max = opts.maxRetries ?? 8;
  while (!opts.signal.aborted) {
    cb.onStatus?.(attempt === 0 ? "connecting" : "reconnecting");
    let ended = false;
    // One controller per attempt: aborted by the caller's signal, or by the idle watchdog.
    const attemptCtl = new AbortController();
    const forwardAbort = () => attemptCtl.abort();
    opts.signal.addEventListener("abort", forwardAbort, { once: true });
    let idleTimer: ReturnType<typeof setTimeout> | undefined;
    const armWatchdog = () => {
      clearTimeout(idleTimer);
      idleTimer = setTimeout(() => attemptCtl.abort(), idleMs);
    };
    armWatchdog();
    try {
      const res = await f(`/api/v1/runs/${runId}/events`, {
        headers: { accept: "text/event-stream", ...(last ? { "last-event-id": last } : {}) },
        credentials: "same-origin",
        signal: attemptCtl.signal,
      });
      if (res.status === 401 || res.status === 404) {
        cb.onStatus?.("closed");
        return;
      }
      if (!res.ok || !res.body) throw new Error(`stream ${res.status}`);
      cb.onStatus?.("open");
      attempt = 0;
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        armWatchdog();
        buf += dec.decode(value, { stream: true });
        const { frames, rest } = parseSse(buf);
        buf = rest;
        for (const fr of frames) {
          if (fr.event === "end") {
            ended = true;
            continue;
          }
          if (!fr.data) continue;
          let parsed;
          try {
            parsed = WorkflowEvent.safeParse(JSON.parse(fr.data));
          } catch {
            parsed = { success: false as const };
          }
          if (!parsed.success) {
            cb.onInvalid?.(fr.data);
            continue;
          }
          last = parsed.data.id;
          cb.onEvent(parsed.data);
        }
      }
    } catch (e) {
      if (opts.signal.aborted) break;
      void e;
    } finally {
      clearTimeout(idleTimer);
      opts.signal.removeEventListener("abort", forwardAbort);
    }
    if (ended || opts.signal.aborted) break;
    attempt += 1;
    if (attempt > max) break;
    const delay = Math.min((opts.baseDelayMs ?? 500) * 2 ** (attempt - 1), 8000);
    await abortableDelay(delay, opts.signal);
  }
  if (!opts.signal.aborted) cb.onStatus?.("closed");
}
