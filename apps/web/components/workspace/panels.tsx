"use client";

import type { CarouselPlan, CreativeBrief, DesignPlan, QualityReport, TemplateRecommendations } from "@ssquare/contracts";
import { Badge, cx } from "../ui";

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  if (v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0)) return null;
  return (
    <div className="grid grid-cols-[120px_1fr] gap-3 border-b border-line py-2 text-[13px] last:border-0">
      <div className="text-muted">{k}</div>
      <div>{Array.isArray(v) ? v.join(", ") : v}</div>
    </div>
  );
}

export function BriefPanel({ brief }: { brief: CreativeBrief }) {
  return (
    <div data-testid="brief-panel">
      <p className="mb-3 font-display text-lg">{brief.goal}</p>
      <Row k="Format" v={`${brief.content_format}${brief.slide_count ? ` · ${brief.slide_count} slides` : ""}`} />
      <Row k="Topic" v={brief.topic} />
      <Row k="Location" v={brief.location} />
      <Row k="Occasion" v={brief.occasion} />
      <Row k="Styles" v={brief.preferred_styles} />
      <Row k="Mood" v={brief.mood_keywords} />
      <Row k="Tone" v={brief.tone} />
      <Row k="Own photos" v={brief.uses_own_photos ? "Yes" : "No"} />
      <Row k="Audience" v={brief.audience} />
      {brief.personalised_from_memory.length > 0 && (
        <div className="mt-3 rounded-lg bg-accent-tint px-3 py-2 text-[12px] text-accent-strong">
          Personalised: {brief.personalised_from_memory.join("; ")}
        </div>
      )}
      {brief.assumptions.length > 0 && (
        <div className="mt-3 text-[12px] text-muted">Assumptions: {brief.assumptions.join(" ")}</div>
      )}
    </div>
  );
}

export function TemplatesPanel({ recs, selectable, chosen, onChoose }: {
  recs: TemplateRecommendations; selectable?: boolean; chosen?: string | null; onChoose?: (id: string) => void;
}) {
  const selected = chosen ?? recs.selected_template_id;
  return (
    <div data-testid="templates-panel">
      <div className="mb-3 text-[12px] text-muted">
        Hybrid search · {String(recs.retrieval.fts ?? 0)} keyword + {String(recs.retrieval.vector ?? 0)} vector candidates · {String(recs.retrieval.embedding_model ?? "")}
      </div>
      <ul className="grid gap-3 xl:grid-cols-2">
        {recs.recommendations.map((r) => (
          <li key={r.template_id}>
            <button type="button" disabled={!selectable} onClick={() => onChoose?.(r.template_id)}
              aria-pressed={selected === r.template_id}
              className={cx("flex w-full gap-3 rounded-xl border bg-surface p-2 text-left transition",
                selected === r.template_id ? "border-accent ring-2 ring-accent/20" : "border-line",
                selectable && "hover:shadow-soft")}>
              {r.thumbnail_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={r.thumbnail_url} alt="" className="h-24 w-[77px] shrink-0 rounded-lg bg-workspace object-cover" />
              ) : <div className="h-24 w-[77px] shrink-0 rounded-lg bg-workspace" />}
              <div className="min-w-0 flex-1 text-[12px]">
                <div className="flex items-center gap-2">
                  <span className="text-[13px] font-medium">{r.rank}. {r.name}</span>
                  {selected === r.template_id && <Badge tone="accent">Selected</Badge>}
                </div>
                <div className="text-muted">{r.category} · {r.style} · {r.page_count} page{r.page_count > 1 ? "s" : ""}</div>
                <ul className="mt-1 list-disc pl-4 text-ink-2">{r.reasons.slice(0, 2).map((x) => <li key={x}>{x}</li>)}</ul>
                {r.caveats.map((c) => <div key={c} className="mt-1 text-warning">{c}</div>)}
                <div className="mt-1 truncate text-[10px] text-subtle" title={r.sources.join(", ")}>Source: {r.sources[0]}</div>
              </div>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function DesignPanel({ design }: { design: DesignPlan }) {
  return (
    <div data-testid="design-panel" className="space-y-4 text-[13px]">
      <p>{design.composition}</p>
      <div>
        <div className="eyebrow mb-2">Colours</div>
        <div className="flex flex-wrap gap-3">
          {design.colours.map((c) => (
            <div key={c.role + c.hex} className="flex items-center gap-2">
              <span className="h-6 w-6 rounded-md border border-line" style={{ background: c.hex }} />
              <span className="text-muted">{c.role}</span> <code className="text-[11px]">{c.hex}</code>
            </div>
          ))}
        </div>
      </div>
      <div>
        <div className="eyebrow mb-2">Typography</div>
        {Object.entries(design.typography).map(([k, v]) => <div key={k}><span className="text-muted">{k}:</span> {v}</div>)}
      </div>
      <div><div className="eyebrow mb-2">Layout</div><ul className="list-disc space-y-1 pl-4">{design.layout.map((l) => <li key={l}>{l}</li>)}</ul></div>
      <div><div className="eyebrow mb-2">Photo placement</div><ul className="list-disc space-y-1 pl-4">{design.photo_placement.map((l) => <li key={l}>{l}</li>)}</ul></div>
      <div className="text-[12px] text-muted">{design.respects_template.join(" ")}</div>
    </div>
  );
}

export function ContentPanel({ content }: { content: CarouselPlan }) {
  return (
    <div data-testid="content-panel">
      <p className="mb-3 text-[13px] text-muted">{content.narrative}</p>
      <ol className="grid grid-cols-2 gap-3 xl:grid-cols-3 2xl:grid-cols-4">
        {content.slides.map((s) => (
          <li key={s.index} className="flex aspect-[4/5] flex-col rounded-xl border border-line bg-surface-2 p-4" data-testid="slide">
            <div className="flex items-center justify-between">
              <span className="eyebrow whitespace-nowrap">Slide {s.index}</span><Badge tone={s.purpose === "cover" ? "plum" : "neutral"}>{s.purpose}</Badge>
            </div>
            {s.kicker && <div className="mt-3 text-[10px] font-semibold tracking-[0.15em] text-muted">{s.kicker}</div>}
            <div className="mt-2 font-display text-lg leading-tight">{s.title}</div>
            {s.body && <p className="mt-2 text-[13px] text-ink-2">{s.body}</p>}
            <div className="mt-auto text-[11px] text-subtle">{s.media_asset_ids.length ? `Photo: ${s.media_asset_ids.join(", ")}` : s.photo_hint}</div>
          </li>
        ))}
      </ol>
      <div className="mt-4 rounded-xl border border-line bg-surface p-3 text-[13px]">
        <div className="eyebrow mb-1">Caption</div>{content.caption}
        <div className="mt-1 text-accent-strong">{content.hashtags.join(" ")}</div>
      </div>
    </div>
  );
}

export function QualityPanel({ q }: { q: QualityReport }) {
  return (
    <div data-testid="quality-panel" className="text-[13px]">
      <div className="mb-3 flex items-center gap-3">
        <Badge tone={q.passed ? "success" : "danger"}>{q.passed ? "Passed" : "Failed"}</Badge>
        <span className="text-muted">Score {Math.round(q.score * 100)} · {q.checks_run.length} checks</span>
      </div>
      {q.issues.length === 0 ? <p className="text-muted">No issues found.</p> : (
        <ul className="space-y-2">
          {q.issues.map((i, n) => (
            <li key={n} className="flex gap-2">
              <Badge tone={i.severity === "error" ? "danger" : i.severity === "warning" ? "warning" : "neutral"}>{i.severity}</Badge>
              <span>{i.slide ? `Slide ${i.slide}: ` : ""}{i.message}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
