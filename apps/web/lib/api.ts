export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

const CSRF = { "x-requested-with": "ssquare-copilot" };

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const res = await fetch(`/api/v1${path}`, {
    credentials: "same-origin",
    ...rest,
    headers: { ...CSRF, ...(json !== undefined ? { "content-type": "application/json" } : {}), ...(headers ?? {}) },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = (body as { error?: { code?: string; message?: string } }).error ?? {};
    throw new ApiError(res.status, err.code ?? "error", err.message ?? `Request failed (${res.status})`);
  }
  return body as T;
}

export type Me = {
  id: string; email: string; display_name: string; role: string; is_demo: boolean;
  personalization_enabled: boolean; memory_retention_days: number; created_at: string;
};
export type Conversation = { id: string; title: string; summary: string | null; created_at: string; updated_at: string };
export type Message = {
  id: string; role: "user" | "assistant" | "system"; content: string; workflow_run_id: string | null;
  created_at: string; meta: Record<string, unknown>;
};
export type RunStatus = "queued" | "running" | "awaiting_input" | "awaiting_approval" | "completed" | "failed" | "rejected" | "cancelled";
export type Run = {
  id: string; conversation_id: string; status: RunStatus; current_node: string | null; intent: string | null;
  state_snapshot: Record<string, unknown>; result: Record<string, unknown> | null; error: string | null;
  proposal_version: number; retry_count: number; input_tokens: number; output_tokens: number; cost_usd: number;
  created_at: string; completed_at: string | null;
};
export type Memory = {
  id: string; category: string; key: string; value: string; source: string; created_at: string;
  updated_at: string; expires_at: string | null;
};
export type ProjectSummary = {
  id: string; name: string; project_type: string; page_count: number; revision: number; status: string;
  created_at: string; updated_at: string; created_from_template_id: string | null; created_by_copilot: boolean;
};

export function timeAgo(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}
