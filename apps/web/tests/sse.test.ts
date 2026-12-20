import { describe, expect, it, vi } from "vitest";
import type { WorkflowEvent } from "@ssquare/contracts";
import { parseSse, streamRunEvents } from "@/lib/sse";
import { goaEvents, sseBody, streamResponse } from "./fixtures";

/** A response that sends `head`, then stays open without data until the request is aborted. */
function hangingResponse(head: string, signal: AbortSignal | null | undefined): Response {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(ctl) {
      ctl.enqueue(enc.encode(head));
      signal?.addEventListener("abort", () => ctl.error(new DOMException("aborted", "AbortError")), { once: true });
    },
  });
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}

/** A response that sends a keepalive comment every `everyMs` for `count` times, then `tail`. */
function keepaliveResponse(tail: string, everyMs: number, count: number): Response {
  const enc = new TextEncoder();
  let sent = 0;
  const body = new ReadableStream<Uint8Array>({
    async pull(ctl) {
      await new Promise((r) => setTimeout(r, everyMs));
      if (sent < count) {
        sent += 1;
        ctl.enqueue(enc.encode(": keepalive\n\n"));
        return;
      }
      ctl.enqueue(enc.encode(tail));
      ctl.close();
    },
  });
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}

describe("parseSse", () => {
  it("parses frames split across chunks and keeps the remainder", () => {
    const { frames, rest } = parseSse("retry: 2000\n\nid: a:1\nevent: x\ndata: {\"a\":1}\n\n: keepalive\n\nid: a:2\nda");
    expect(frames.map((f) => f.id)).toEqual([undefined, "a:1"]);
    expect(frames[1]?.data).toBe('{"a":1}');
    expect(rest).toBe("id: a:2\nda");
  });
});

describe("streamRunEvents", () => {
  it("streams and validates every event of a real workflow", async () => {
    const got: WorkflowEvent[] = [];
    const fetchImpl = vi.fn(async () => streamResponse(sseBody(goaEvents)));
    await streamRunEvents("r", { onEvent: (e) => got.push(e) }, { signal: new AbortController().signal, fetchImpl });
    expect(got.map((e) => e.seq)).toEqual(goaEvents.map((e) => e.seq));
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("reconnects with Last-Event-ID after a dropped connection", async () => {
    const half = Math.floor(goaEvents.length / 2);
    const calls: (string | undefined)[] = [];
    const fetchImpl = vi.fn(async (_url: string, init?: RequestInit) => {
      const h = (init?.headers ?? {}) as Record<string, string>;
      calls.push(h["last-event-id"]);
      return calls.length === 1 ? streamResponse(sseBody(goaEvents.slice(0, half), false)) : streamResponse(sseBody(goaEvents.slice(half)));
    });
    const got: number[] = [];
    const statuses: string[] = [];
    await streamRunEvents("r", { onEvent: (e) => got.push(e.seq), onStatus: (s) => statuses.push(s) },
      { signal: new AbortController().signal, fetchImpl: fetchImpl as unknown as typeof fetch, baseDelayMs: 1 });
    expect(calls).toEqual([undefined, goaEvents[half - 1]!.id]);
    expect(got).toEqual(goaEvents.map((e) => e.seq));
    expect(statuses).toContain("reconnecting");
  });

  it("drops events that fail the contract instead of crashing", async () => {
    const bad = `id: x:1\nevent: agent_started\ndata: {"type":"agent_thought"}\n\n` + sseBody(goaEvents.slice(0, 2));
    const invalid: string[] = [];
    const got: number[] = [];
    await streamRunEvents("r", { onEvent: (e) => got.push(e.seq), onInvalid: (r) => invalid.push(r) },
      { signal: new AbortController().signal, fetchImpl: async () => streamResponse(bad) });
    expect(invalid).toHaveLength(1);
    expect(got).toEqual([1, 2]);
  });

  it("reconnects with Last-Event-ID when a connection goes silent past the idle timeout", async () => {
    const half = Math.floor(goaEvents.length / 2);
    const calls: (string | undefined)[] = [];
    const fetchImpl = vi.fn(async (_url: string, init?: RequestInit) => {
      const h = (init?.headers ?? {}) as Record<string, string>;
      calls.push(h["last-event-id"]);
      return calls.length === 1
        ? hangingResponse(sseBody(goaEvents.slice(0, half), false), init?.signal)
        : streamResponse(sseBody(goaEvents.slice(half)));
    });
    const got: number[] = [];
    const statuses: string[] = [];
    await streamRunEvents("r", { onEvent: (e) => got.push(e.seq), onStatus: (s) => statuses.push(s) },
      { signal: new AbortController().signal, fetchImpl: fetchImpl as unknown as typeof fetch, baseDelayMs: 1, idleTimeoutMs: 50 });
    expect(calls).toEqual([undefined, goaEvents[half - 1]!.id]);
    expect(got).toEqual(goaEvents.map((e) => e.seq));
    expect(statuses).toEqual(["connecting", "open", "reconnecting", "open", "closed"]);
  });

  it("keeps a connection that only sends keepalives within the idle timeout", async () => {
    const fetchImpl = vi.fn(async () => keepaliveResponse(sseBody(goaEvents), 20, 8));
    const got: number[] = [];
    await streamRunEvents("r", { onEvent: (e) => got.push(e.seq) },
      { signal: new AbortController().signal, fetchImpl, baseDelayMs: 1, idleTimeoutMs: 80 });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(got).toEqual(goaEvents.map((e) => e.seq));
  });

  it("stops on 401", async () => {
    const fetchImpl = vi.fn(async () => new Response("", { status: 401 }));
    await streamRunEvents("r", { onEvent: () => {} }, { signal: new AbortController().signal, fetchImpl });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("stops immediately when aborted during retry backoff without emitting stale closed status", async () => {
    const ctl = new AbortController();
    const statuses: string[] = [];
    const fetchImpl = vi.fn(async () => {
      throw new Error("connection reset");
    });
    const t0 = Date.now();
    const p = streamRunEvents(
      "r",
      { onEvent: () => {}, onStatus: (s) => statuses.push(s) },
      { signal: ctl.signal, fetchImpl: fetchImpl as unknown as typeof fetch, baseDelayMs: 5_000 },
    );
    await new Promise((r) => setTimeout(r, 20));
    ctl.abort();
    await p;
    expect(Date.now() - t0).toBeLessThan(1_000);
    expect(statuses).not.toContain("closed");
  });
});
