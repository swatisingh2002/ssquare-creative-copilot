"""Deterministic quality checks. The Quality Agent runs these first; an optional model review
adds tone notes. Checks are pure functions so they are unit-testable and used by evals."""

from __future__ import annotations

import re
from typing import Any

from ssquare_adapter import InvalidRequest, page_plan
from ssquare_adapter.models import TemplateDetail

from ..guardrails.injection import scan_for_injection
from ..schemas.creative import CarouselPlan, CreativeBrief, DesignPlan, QualityIssue, QualityReport

CLAIMS = re.compile(r"(\b(best|#1|number one|no\.? ?1|guaranteed?|cheapest|award[- ]winning|world[- ]famous|"
                    r"100%|top[- ]rated)\b|₹\s?\d|\$\s?\d|\brs\.?\s?\d|\b\d(\.\d)?\s?(stars?|/5|/10)\b)", re.I)
CHECKS = ["slide_count", "required_fields", "structure", "text_length", "template_match", "fonts", "contrast",
          "page_feasibility", "unsupported_claims", "brief_consistency", "injection_in_output", "missing_info"]


def _lum(hexv: str) -> float:
    h = hexv.lstrip("#")
    def ch(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def run_checks(brief: CreativeBrief, design: DesignPlan, content: CarouselPlan, template: TemplateDetail,
               limits: list[dict[str, int]], user_text: str) -> list[QualityIssue]:
    issues: list[QualityIssue] = []
    add = issues.append
    n = len(content.slides)
    want = brief.slide_count or 1
    if n != want:
        add(QualityIssue(code="slide_count", severity="error", fixable_by="content",
                         message=f"The plan has {n} slides but the brief asks for {want}."))
    for s in content.slides:
        lim = limits[min(s.index, len(limits)) - 1] if limits else {"title": 60, "body": 220, "kicker": 40}
        if not s.title.strip():
            add(QualityIssue(code="missing_title", severity="error", slide=s.index, fixable_by="content",
                             message="Slide has no title."))
        if len(s.title) > lim["title"]:
            add(QualityIssue(code="title_too_long", severity="error", slide=s.index, fixable_by="content",
                             message=f"Title is {len(s.title)} characters; this slide fits {lim['title']}."))
        if s.body and lim["body"] and len(s.body) > lim["body"]:
            add(QualityIssue(code="body_too_long", severity="error", slide=s.index, fixable_by="content",
                             message=f"Text is {len(s.body)} characters; this slide fits {lim['body']}."))
        if s.body and not lim["body"]:
            add(QualityIssue(code="no_body_slot", severity="info", slide=s.index, fixable_by="none",
                             message="This slide's layout has no body text area; the text goes in the caption."))
    if n >= 3 and (content.slides[0].purpose != "cover" or content.slides[-1].purpose != "closing"):
        add(QualityIssue(code="structure", severity="warning", fixable_by="content",
                         message="A carousel should open with a cover and end with a closing slide."))
    if design.template_id != template.id:
        add(QualityIssue(code="template_mismatch", severity="error", fixable_by="design",
                         message="The design plan is for a different template."))
    bad_fonts = sorted(set(design.typography.values()) - set(template.font_families))
    if bad_fonts:
        add(QualityIssue(code="font_not_in_template", severity="error", fixable_by="design",
                         message=f"Fonts {', '.join(bad_fonts)} are not part of the template."))
    bg = next((c.hex for c in design.colours if c.role == "background"), None)
    fg = next((c.hex for c in design.colours if c.role == "text"), None)
    if bg and fg and contrast(bg, fg) < 4.5:
        add(QualityIssue(code="low_contrast", severity="warning", fixable_by="design",
                         message=f"Text and background contrast is {contrast(bg, fg):.1f}:1; aim for 4.5:1."))
    try:
        page_plan(template, n)
    except InvalidRequest as e:
        add(QualityIssue(code="page_feasibility", severity="error", fixable_by="user", message=str(e)[:240]))
    texts = [(s.index, f"{s.title} {s.body or ''} {s.kicker or ''}") for s in content.slides]
    texts.append((None, content.caption))
    for idx, t in texts:
        for m in CLAIMS.finditer(t):
            if m.group(0).lower() not in user_text.lower():
                add(QualityIssue(code="unsupported_claim", severity="error", slide=idx, fixable_by="content",
                                 message=f"'{m.group(0)}' is a claim the user did not provide."))
                break
        if scan_for_injection(t):
            add(QualityIssue(code="injection_in_output", severity="error", slide=idx, fixable_by="content",
                             message="Output contains instruction-like text."))
    if brief.location:
        joined = " ".join(t for _, t in texts).lower()
        if brief.location.lower() not in joined:
            add(QualityIssue(code="location_missing", severity="warning", fixable_by="content",
                             message=f"The plan never mentions {brief.location}."))
    for m in brief.missing_info:
        if not m.essential:
            add(QualityIssue(code=f"missing_{m.field}", severity="info", fixable_by="user", message=m.question))
    return issues


def build_report(issues: list[QualityIssue]) -> QualityReport:
    errors = sum(1 for i in issues if i.severity == "error")
    warns = sum(1 for i in issues if i.severity == "warning")
    score = max(0.0, 1 - 0.25 * errors - 0.05 * warns)
    return QualityReport(passed=errors == 0, score=round(score, 3), checks_run=CHECKS, issues=issues)


def slot_limits(template: TemplateDetail) -> dict[str, int]:
    from ssquare_adapter.mapping import _roles

    titles, bodies, kickers = [], [], []
    for p in template.pages:
        r = _roles(p.text_slots)
        if "title" in r:
            titles.append(r["title"].max_chars)
        if "body" in r:
            bodies.append(r["body"].max_chars)
        if "kicker" in r:
            kickers.append(r["kicker"].max_chars)
    return {"title": max(12, min(60, min(titles) if titles else 40)),
            "body": max(40, min(220, min(bodies) if bodies else 140)),
            "kicker": max(8, min(40, min(kickers) if kickers else 28))}


def slide_limits(template: TemplateDetail, n: int) -> list[dict[str, int]]:
    """Per-slide limits from the template page each slide will use (see ssquare_adapter.mapping.page_plan)."""
    from ssquare_adapter.mapping import _roles

    base = slot_limits(template)
    try:
        plan = page_plan(template, n)
    except InvalidRequest:
        return [base] * n
    out = []
    for idx in plan:
        r = _roles(template.pages[idx].text_slots)
        out.append({"title": min(60, r["title"].max_chars) if "title" in r else base["title"],
                    "body": min(220, r["body"].max_chars) if "body" in r else 0,
                    "kicker": min(40, r["kicker"].max_chars) if "kicker" in r else 0})
    return out


def summarize(issues: list[QualityIssue]) -> dict[str, Any]:
    return {"errors": sum(i.severity == "error" for i in issues), "warnings": sum(i.severity == "warning" for i in issues)}
