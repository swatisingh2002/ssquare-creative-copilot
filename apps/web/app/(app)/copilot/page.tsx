"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Composer, EXAMPLES } from "@/components/workspace/composer";
import { ErrorNote, PageHeader } from "@/components/ui";
import { api, ApiError, type Conversation } from "@/lib/api";

export default function NewCopilot() {
  const router = useRouter();
  const [err, setErr] = useState<string | null>(null);
  async function start(text: string) {
    setErr(null);
    try {
      const c = await api<Conversation>("/conversations", { method: "POST", json: {} });
      await api(`/conversations/${c.id}/messages`, { method: "POST", json: { content: text } });
      router.push(`/copilot/${c.id}`);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Something went wrong.");
    }
  }
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader eyebrow="New request" title="What would you like to create?"
        description="Describe the post, carousel, story or collage. The Copilot writes a brief, finds ssquare templates, plans the design and text, checks it, and asks for your approval before creating anything." />
      {err && <div className="mb-4"><ErrorNote>{err}</ErrorNote></div>}
      <Composer onSend={start} />
      <div className="mt-6"><div className="eyebrow mb-2">Try an example</div>
        <ul className="space-y-2">{EXAMPLES.map((x) => (
          <li key={x}><button className="w-full rounded-xl border border-line bg-surface px-4 py-3 text-left text-sm hover:shadow-soft" onClick={() => start(x)}>{x}</button></li>
        ))}</ul>
      </div>
    </div>
  );
}
