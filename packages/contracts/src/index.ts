/**
 * Versioned contracts shared by the web app and checked against the Python API.
 * The API's Pydantic models are the source of truth; tests/contract.test.ts validates fixtures
 * that the API test suite generates (packages/contracts/fixtures) against these schemas.
 */
import { z } from "zod";

export const EVENT_SCHEMA_VERSION = 1;

export const EventType = z.enum([
  "workflow_started",
  "agent_started",
  "agent_progress",
  "tool_requested",
  "tool_completed",
  "approval_required",
  "workflow_paused",
  "workflow_resumed",
  "workflow_completed",
  "workflow_failed",
]);
export type EventType = z.infer<typeof EventType>;

export const WorkflowEvent = z.object({
  id: z.string().regex(/^[0-9a-f-]{36}:\d+$/),
  run_id: z.string().uuid(),
  seq: z.number().int().positive(),
  type: EventType,
  v: z.literal(EVENT_SCHEMA_VERSION),
  ts: z.string(),
  data: z.record(z.string(), z.unknown()),
});
export type WorkflowEvent = z.infer<typeof WorkflowEvent>;

export const Style = z.enum(["minimal", "editorial", "modern", "playful", "retro", "cinematic", "handmade", "bold"]);

export const MissingInfo = z.object({
  field: z.enum(["content_format", "topic", "slide_count", "audience", "tone", "photos"]),
  question: z.string(),
  essential: z.boolean(),
});

export const CreativeBrief = z.object({
  goal: z.string(),
  content_format: z.enum(["carousel", "post", "story", "collage", "unknown"]),
  platform: z.enum(["instagram", "generic"]),
  topic: z.string().nullable(),
  occasion: z.string().nullable(),
  location: z.string().nullable(),
  slide_count: z.number().int().min(1).max(10).nullable(),
  slide_count_explicit: z.boolean().default(false),
  aspect: z.enum(["square", "portrait", "story", "landscape"]).nullable(),
  preferred_styles: z.array(Style),
  mood_keywords: z.array(z.string()),
  tone: z.string().nullable(),
  audience: z.string().nullable(),
  colours: z.array(z.string()),
  uses_own_photos: z.boolean(),
  must_include: z.array(z.string()),
  assumptions: z.array(z.string()),
  missing_info: z.array(MissingInfo),
  personalised_from_memory: z.array(z.string()),
});
export type CreativeBrief = z.infer<typeof CreativeBrief>;

export const TemplateRecommendation = z.object({
  template_id: z.string(),
  name: z.string(),
  rank: z.number().int(),
  score: z.number(),
  page_count: z.number().int(),
  project_type: z.string(),
  style: z.string(),
  category: z.string(),
  reasons: z.array(z.string()).min(1),
  caveats: z.array(z.string()),
  sources: z.array(z.string()).min(1),
  thumbnail_url: z.string().nullable(),
});
export type TemplateRecommendation = z.infer<typeof TemplateRecommendation>;

export const TemplateRecommendations = z.object({
  query: z.string(),
  filters: z.record(z.string(), z.string()),
  recommendations: z.array(TemplateRecommendation),
  selected_template_id: z.string().nullable(),
  retrieval: z.record(z.string(), z.union([z.string(), z.number()])),
});
export type TemplateRecommendations = z.infer<typeof TemplateRecommendations>;

export const DesignPlan = z.object({
  template_id: z.string(),
  composition: z.string(),
  layout: z.array(z.string()),
  colours: z.array(z.object({ hex: z.string().regex(/^#[0-9A-Fa-f]{6}$/), role: z.enum(["background", "text", "accent", "highlight"]) })),
  typography: z.record(z.string(), z.string()),
  photo_placement: z.array(z.string()),
  respects_template: z.array(z.string()),
});
export type DesignPlan = z.infer<typeof DesignPlan>;

export const SlideContent = z.object({
  index: z.number().int().min(1),
  purpose: z.enum(["cover", "story", "highlight", "tips", "closing"]),
  title: z.string().min(1).max(60),
  body: z.string().max(220).nullable(),
  kicker: z.string().max(40).nullable(),
  photo_hint: z.string().nullable(),
  media_asset_ids: z.array(z.string()),
});
export type SlideContent = z.infer<typeof SlideContent>;

export const CarouselPlan = z.object({
  title: z.string(),
  narrative: z.string(),
  slides: z.array(SlideContent).min(1).max(10),
  caption: z.string(),
  hashtags: z.array(z.string()),
});
export type CarouselPlan = z.infer<typeof CarouselPlan>;

export const QualityIssue = z.object({
  code: z.string(),
  severity: z.enum(["error", "warning", "info"]),
  message: z.string(),
  slide: z.number().int().nullable(),
  fixable_by: z.enum(["content", "design", "user", "none"]),
});
export const QualityReport = z.object({
  passed: z.boolean(),
  score: z.number().min(0).max(1),
  checks_run: z.array(z.string()),
  issues: z.array(QualityIssue),
});
export type QualityReport = z.infer<typeof QualityReport>;

export const ProposedAction = z.object({
  tool: z.literal("create_project_draft"),
  summary: z.string(),
  params: z.object({
    name: z.string(),
    template_id: z.string(),
    template_version: z.number().int(),
    slide_count: z.number().int(),
    slides: z.array(SlideContent),
  }),
  reversible: z.boolean(),
  target_system: z.enum(["ssquare_mock", "ssquare_api"]),
});

export const Proposal = z.object({
  version: z.number().int().min(1),
  brief: CreativeBrief,
  recommendations: TemplateRecommendations,
  design: DesignPlan,
  content: CarouselPlan,
  quality: QualityReport,
  action: ProposedAction,
});
export type Proposal = z.infer<typeof Proposal>;

export const ApprovalStatus = z.enum(["pending", "approved", "rejected", "changes_requested", "expired", "superseded", "executed"]);
export const ApprovalView = z.object({
  approval_id: z.string().uuid(),
  run_id: z.string().uuid(),
  action_name: z.string(),
  action_params: z.record(z.string(), z.unknown()),
  proposal: z.record(z.string(), z.unknown()),
  proposal_version: z.number().int(),
  proposal_hash: z.string().length(64),
  status: ApprovalStatus,
  decision_note: z.string().nullable(),
  expires_at: z.string(),
  created_at: z.string(),
  decided_at: z.string().nullable(),
  executed_at: z.string().nullable(),
});
export type ApprovalView = z.infer<typeof ApprovalView>;

export const DraftResult = z.object({
  project_id: z.string(),
  revision: z.number().int(),
  name: z.string(),
  page_count: z.number().int(),
  open_url_path: z.string(),
  is_mock: z.boolean(),
  adapter: z.string(),
  created: z.boolean(),
});
export type DraftResult = z.infer<typeof DraftResult>;

/** Payload shapes of specific event types (checked where the UI relies on them). */
export const AgentOutput = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("brief"), data: CreativeBrief }),
  z.object({ kind: z.literal("recommendations"), data: TemplateRecommendations }),
  z.object({ kind: z.literal("design"), data: DesignPlan }),
  z.object({ kind: z.literal("content"), data: CarouselPlan }),
  z.object({ kind: z.literal("quality"), data: QualityReport }),
]);
export type AgentOutput = z.infer<typeof AgentOutput>;

export const ApprovalRequiredData = z.object({
  approval_id: z.string().uuid(),
  proposal_version: z.number().int(),
  summary: z.string(),
  expires_at: z.string().optional(),
  proposal: Proposal.optional(),
});
export type ApprovalRequiredData = z.infer<typeof ApprovalRequiredData>;

export const ApiError = z.object({ error: z.object({ code: z.string(), message: z.string() }) });
