/**
 * Pure reducer from workflow events to what the workspace shows. Idempotent by event seq, so
 * replays after reconnection or refresh never duplicate timeline items.
 */
import {
  AgentOutput,
  ApprovalRequiredData,
  type CarouselPlan,
  type CreativeBrief,
  type DesignPlan,
  type Proposal,
  type QualityReport,
  type TemplateRecommendations,
  type WorkflowEvent,
} from "@ssquare/contracts";

export type TimelineItem = {
  seq: number;
  kind: "start" | "agent" | "progress" | "tool" | "approval" | "pause" | "resume" | "done" | "failed";
  title: string;
  detail?: string;
  agent?: string;
  ok?: boolean;
  ts: string;
};

export type RunView = {
  lastSeq: number;
  lastEventId?: string;
  status: "idle" | "running" | "awaiting_input" | "awaiting_approval" | "completed" | "failed" | "rejected";
  activeAgent?: string;
  timeline: TimelineItem[];
  brief?: CreativeBrief;
  recommendations?: TemplateRecommendations;
  design?: DesignPlan;
  content?: CarouselPlan;
  quality?: QualityReport;
  approval?: { approval_id: string; proposal_version: number; summary: string; expires_at?: string; proposal?: Proposal };
  questions?: { field: string; question: string }[];
  result?: Record<string, unknown> | null;
  answer?: string | null;
  outcome?: string;
  error?: { message: string; retryable: boolean };
};

export const emptyRun = (): RunView => ({ lastSeq: 0, status: "idle", timeline: [] });

const s = (v: unknown) => (typeof v === "string" ? v : undefined);

export function reduceEvent(v: RunView, ev: WorkflowEvent): RunView {
  if (ev.seq <= v.lastSeq) return v;
  const d = ev.data as Record<string, unknown>;
  const next: RunView = { ...v, lastSeq: ev.seq, lastEventId: ev.id, timeline: [...v.timeline] };
  const push = (item: Omit<TimelineItem, "seq" | "ts">) => next.timeline.push({ ...item, seq: ev.seq, ts: ev.ts });
  switch (ev.type) {
    case "workflow_started":
      next.status = "running";
      push({ kind: "start", title: "Workflow started" });
      break;
    case "workflow_resumed":
      next.status = "running";
      next.error = undefined;
      push({ kind: "resume", title: d.retry ? "Retrying from the last checkpoint" : "Resumed" });
      break;
    case "agent_started":
      next.status = "running";
      next.activeAgent = s(d.agent);
      push({ kind: "agent", title: `${s(d.agent) ?? "Agent"} started`, agent: s(d.agent) });
      break;
    case "agent_progress": {
      push({ kind: "progress", title: s(d.message) ?? "Progress", agent: s(d.agent) });
      const out = AgentOutput.safeParse(d.output);
      if (out.success) {
        const o = out.data;
        if (o.kind === "brief") next.brief = o.data;
        if (o.kind === "recommendations") next.recommendations = o.data;
        if (o.kind === "design") next.design = o.data;
        if (o.kind === "content") next.content = o.data;
        if (o.kind === "quality") next.quality = o.data;
      }
      break;
    }
    case "tool_requested":
      push({ kind: "tool", title: `Calling ${s(d.tool)}`, detail: s(d.why) });
      break;
    case "tool_completed":
      push({ kind: "tool", title: `${s(d.tool)} ${d.ok ? "completed" : "failed"}`, detail: s(d.summary), ok: Boolean(d.ok) });
      break;
    case "approval_required": {
      const a = ApprovalRequiredData.safeParse(d);
      if (a.success) next.approval = a.data;
      push({ kind: "approval", title: "Your approval is needed", detail: s(d.summary) });
      break;
    }
    case "workflow_paused":
      next.activeAgent = undefined;
      if (d.reason === "approval") next.status = "awaiting_approval";
      else {
        next.status = "awaiting_input";
        next.questions = (d.questions as { field: string; question: string }[] | undefined) ?? [];
      }
      push({ kind: "pause", title: d.reason === "approval" ? "Paused for approval" : "Waiting for your answer" });
      break;
    case "workflow_completed":
      next.activeAgent = undefined;
      next.outcome = s(d.outcome);
      next.status = d.outcome === "rejected" ? "rejected" : "completed";
      next.result = (d.result as Record<string, unknown> | null) ?? null;
      next.answer = s(d.answer) ?? null;
      if (d.outcome === "rejected") next.approval = undefined;
      push({ kind: "done", title: d.outcome === "rejected" ? "Proposal rejected" : "Workflow completed" });
      break;
    case "workflow_failed":
      next.activeAgent = undefined;
      next.status = "failed";
      next.error = { message: s(d.error) ?? "Failed", retryable: Boolean(d.retryable) };
      push({ kind: "failed", title: "Workflow failed", detail: s(d.error) });
      break;
  }
  return next;
}

export function reduceEvents(events: WorkflowEvent[], start: RunView = emptyRun()): RunView {
  return events.reduce(reduceEvent, start);
}
