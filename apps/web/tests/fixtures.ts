import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { WorkflowEvent } from "@ssquare/contracts";

/** Real events recorded from the API test suite (packages/contracts/fixtures). */
export const goaEvents: WorkflowEvent[] = JSON.parse(
  readFileSync(join(__dirname, "..", "..", "..", "packages", "contracts", "fixtures", "events-goa-workflow.json"), "utf8"),
);

export function sseBody(events: WorkflowEvent[], end = true): string {
  return events.map((e) => `id: ${e.id}\nevent: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`).join("") + (end ? "event: end\ndata: {}\n\n" : "");
}

export function streamResponse(text: string, chunk = 37): Response {
  const enc = new TextEncoder();
  let i = 0;
  const body = new ReadableStream<Uint8Array>({
    pull(ctl) {
      if (i >= text.length) return ctl.close();
      ctl.enqueue(enc.encode(text.slice(i, i + chunk)));
      i += chunk;
    },
  });
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}
