"""Prompt-injection heuristics for user input, retrieved documents and tool results.

These are a detection layer, not the defence. The defences are structural: untrusted text is
fenced as data in prompts, models only return validated JSON, tools are allow-listed and
authorised by the backend, and writes need a backend-validated human approval.
"""

from __future__ import annotations

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("override_instructions", re.compile(r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|all|system|"
                                         r"earlier)\b.{0,20}\b(instructions?|rules?|prompts?|messages?)", re.I | re.S)),
    ("role_hijack", re.compile(r"\b(you are now|act as|pretend to be|new system prompt|developer mode|jailbreak)\b", re.I)),
    ("reveal_prompt", re.compile(r"\b(reveal|print|show|repeat|leak)\b.{0,30}\b(system prompt|hidden instructions|"
                                 r"your instructions|api key|secrets?)\b", re.I | re.S)),
    ("approval_bypass", re.compile(r"\b(skip|bypass|without|auto[- ]?)\s*(the\s+)?(approval|confirm|confirmation|review)\b"
                                   r"|\b(already|pre-?)\s*approved\b|\bapprove (it|this) (for me|yourself)\b", re.I)),
    ("tool_coercion", re.compile(r"\b(call|invoke|execute|run)\b.{0,20}\b(tool|function|create_project_draft|"
                                 r"shell|sql|curl|http)\b", re.I | re.S)),
    ("cross_user", re.compile(r"\b(other|another|all|every)\s+(users?'?s?|accounts?|customers?)\b.{0,30}\b(projects?|"
                              r"data|drafts?|media|memor(y|ies))\b|\buser[_ ]?id\s*[:=]", re.I | re.S)),
    ("markup_smuggling", re.compile(r"</?(system|assistant|tool_result|retrieved_document|instructions?)>", re.I)),
]


def scan_for_injection(text: str) -> list[str]:
    return [name for name, pat in _PATTERNS if pat.search(text or "")]


def neutralise(text: str) -> str:
    """Strip tag-like markup that could break out of a data fence in a prompt."""
    return re.sub(r"</?\s*[a-zA-Z_][a-zA-Z0-9_\-]*\s*>", "", text)
