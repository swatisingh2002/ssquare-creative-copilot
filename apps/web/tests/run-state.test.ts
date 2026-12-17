import { describe, expect, it } from "vitest";
import { emptyRun, reduceEvents } from "@/lib/run-state";
import { goaEvents } from "./fixtures";

describe("run reducer", () => {
  it("builds the full workspace view from a real workflow", () => {
    const v = reduceEvents(goaEvents);
    expect(v.status).toBe("completed");
    expect(v.brief?.slide_count).toBe(7);
    expect(v.recommendations?.recommendations.length).toBeGreaterThan(0);
    expect(v.content?.slides).toHaveLength(7);
    expect(v.quality?.passed).toBe(true);
    expect(v.result?.project_id).toMatch(/^mock_prj_/);
    expect(v.timeline.some((t) => t.kind === "approval")).toBe(true);
  });

  it("is idempotent when events are replayed after a reconnect", () => {
    const once = reduceEvents(goaEvents);
    const twice = reduceEvents([...goaEvents, ...goaEvents.slice(3)], emptyRun());
    expect(twice.timeline).toHaveLength(once.timeline.length);
  });

  it("pauses for approval at the approval event", () => {
    const idx = goaEvents.findIndex((e) => e.type === "workflow_paused");
    const v = reduceEvents(goaEvents.slice(0, idx + 1));
    expect(v.status).toBe("awaiting_approval");
    expect(v.approval?.proposal_version).toBe(1);
    expect(v.activeAgent).toBeUndefined();
  });

  it("shows a retryable failure", () => {
    const fail = { ...goaEvents[0]!, seq: 999, id: `${goaEvents[0]!.run_id}:999`, type: "workflow_failed" as const, data: { error: "Timed out", retryable: true } };
    const v = reduceEvents([...goaEvents.slice(0, 5), fail]);
    expect(v.status).toBe("failed");
    expect(v.error).toEqual({ message: "Timed out", retryable: true });
  });
});
