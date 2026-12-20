"""Sensitive-data redaction for logs, traces, audit records and stored tool arguments."""

from __future__ import annotations

import re
from typing import Any

# Secrets are removed wherever they appear.
_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-~+/]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)\b(api[_-]?key|secret|password|passwd|token|authorization)\b(\s*[:=]\s*)(\"?)[^\s\"',}]+"),
     r"\1\2\3[REDACTED]"),
    (re.compile(r"ssq_pat_[A-Za-z0-9_\-]{10,}"), "[REDACTED_TOKEN]"),
]
# Personal data is matched by digit and character shapes, which random identifiers can share by chance.
_PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[EMAIL]"),
    (re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"), "[PHONE]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[CARD_NUMBER]"),
]
# Machine identifiers the app itself generates: UUIDs, hex digests (32+ characters) and prefixed hex ids such as
# mock_prj_3fa9c01d2b7e4a10.
# About 1 in 200 of them contains a digit run that looks like a phone or card number. Rewriting one would break
# the approval, run or draft it names, so the personal-data patterns skip them. Digests and prefixed ids need at
# least one hex letter, so a phone number written as user_9876543210 is still redacted.
_IDENTIFIER = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
    r"|\b(?=[0-9a-f]*[a-f])[0-9a-f]{32,}\b"
    r"|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)*_(?=[0-9a-f]*[a-f])[0-9a-f]{8,}\b")
_SENSITIVE_KEYS = re.compile(r"(?i)(password|secret|token|api[_-]?key|authorization|cookie|access_token)")


def _redact_pii(text: str) -> str:
    for pat, repl in _PII_PATTERNS:
        text = pat.sub(repl, text)
    return text


def redact_text(text: str) -> str:
    for pat, repl in _SECRET_PATTERNS:
        text = pat.sub(repl, text)
    out, pos = [], 0
    for m in _IDENTIFIER.finditer(text):
        out.append(_redact_pii(text[pos:m.start()]))
        out.append(m.group())
        pos = m.end()
    out.append(_redact_pii(text[pos:]))
    return "".join(out)


def redact(value: Any) -> Any:
    """Recursively redact a JSON-like value. Keys that name secrets are blanked entirely."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if _SENSITIVE_KEYS.search(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    return value
