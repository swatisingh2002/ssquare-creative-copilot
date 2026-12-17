"use client";

import { useState } from "react";
import { Button } from "../ui";

export const EXAMPLES = [
  "I visited Goa with my friends. Help me create a seven-slide Instagram carousel using my photos. I want a relaxed travel-diary aesthetic.",
  "Make a 5-slide carousel for my sister's birthday party, fun and playful.",
  "Create a story announcing our café opening in Jaipur, modern style.",
];

export function Composer({ onSend, disabled, placeholder, max = 4000 }: {
  onSend: (text: string) => Promise<void> | void; disabled?: boolean; placeholder?: string; max?: number;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const over = text.length > max;
  async function submit() {
    const t = text.trim();
    if (!t || over) return;
    setBusy(true);
    try {
      await onSend(t);
      setText("");
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="rounded-2xl border border-line-strong bg-surface p-3 shadow-card" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
      <label htmlFor="composer" className="sr-only">Describe what you want to create</label>
      <textarea id="composer" data-testid="composer" value={text} onChange={(e) => setText(e.target.value)} rows={3}
        placeholder={placeholder ?? "Describe a post, carousel, story or collage…"}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void submit(); }}
        className="w-full resize-none bg-transparent text-[15px] outline-none placeholder:text-subtle" />
      <div className="flex items-center justify-between">
        <span className={over ? "text-[12px] text-danger" : "text-[12px] text-subtle"}>{text.length}/{max}</span>
        <Button type="submit" variant="primary" disabled={disabled || busy || !text.trim() || over}>{busy ? "Sending…" : "Send"}</Button>
      </div>
    </form>
  );
}
