import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApprovalCard } from "@/components/workspace/approval";
import { Timeline } from "@/components/workspace/timeline";
import { reduceEvents } from "@/lib/run-state";
import { goaEvents } from "./fixtures";

const paused = reduceEvents(goaEvents.slice(0, goaEvents.findIndex((e) => e.type === "workflow_paused") + 1));

afterEach(() => vi.restoreAllMocks());

describe("Timeline", () => {
  it("renders user-safe events and the active agent", () => {
    render(<Timeline items={paused.timeline} active="Design Agent" connection="reconnecting" />);
    expect(screen.getByText("Design Agent is working…")).toBeInTheDocument();
    expect(screen.getByText("Reconnecting…")).toBeInTheDocument();
    expect(screen.getByText("Paused for approval")).toBeInTheDocument();
  });
});

describe("ApprovalCard", () => {
  it("sends an approval bound to the proposal version", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    const onDecided = vi.fn();
    render(<ApprovalCard approval={{ ...paused.approval!, expires_at: new Date(Date.now() + 600000).toISOString() }} onDecided={onDecided} />);
    await userEvent.click(screen.getByRole("button", { name: "Approve and create draft" }));
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain(`/approvals/${paused.approval!.approval_id}/decision`);
    expect(JSON.parse(String(init!.body))).toMatchObject({ decision: "approve", proposal_version: 1 });
    expect((init!.headers as Record<string, string>)["x-requested-with"]).toBe("ssquare-copilot");
    expect(onDecided).toHaveBeenCalled();
  });

  it("shows the server's refusal (for example a stale version)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ error: { code: "stale_proposal", message: "The proposal changed since you reviewed it." } }), { status: 409 }));
    render(<ApprovalCard approval={{ ...paused.approval!, expires_at: new Date(Date.now() + 600000).toISOString() }} onDecided={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The proposal changed");
  });

  it("offers re-issue instead of approve when expired", () => {
    render(<ApprovalCard approval={{ ...paused.approval!, expires_at: new Date(Date.now() - 1000).toISOString() }} onDecided={() => {}} />);
    expect(screen.queryByRole("button", { name: "Approve and create draft" })).toBeNull();
    expect(screen.getByRole("button", { name: "Re-issue proposal" })).toBeInTheDocument();
  });

  it("requires a note or template before requesting changes", async () => {
    render(<ApprovalCard approval={{ ...paused.approval!, expires_at: new Date(Date.now() + 600000).toISOString() }} recs={paused.recommendations} onDecided={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Request changes" }));
    const send = screen.getByRole("button", { name: "Send changes" });
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox"), "Shorter please");
    expect(send).toBeEnabled();
  });
});
