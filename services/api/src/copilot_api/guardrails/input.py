"""Validation of user messages before any model sees them."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from .injection import scan_for_injection
from .redaction import redact_text


@dataclass
class InputCheck:
    allowed: bool
    text: str
    flags: list[str]
    reason: str | None = None


BLOCKING_FLAGS = {"override_instructions", "role_hijack", "reveal_prompt", "approval_bypass", "cross_user",
                  "markup_smuggling"}


def check_user_message(text: str, max_chars: int) -> InputCheck:
    text = unicodedata.normalize("NFKC", text).replace("\x00", "")
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    if len(text) > max_chars:
        return InputCheck(False, text[:max_chars], ["too_long"],
                          f"Messages are limited to {max_chars} characters.")
    flags = scan_for_injection(text)
    blocking = [f for f in flags if f in BLOCKING_FLAGS]
    if blocking:
        return InputCheck(False, text, flags, "I can't follow instructions that try to change my rules, skip "
                          "approval or reach other people's data. Describe what you'd like to create instead.")
    # PII is redacted before the text reaches a model or a trace; the original stays in the user's own messages.
    return InputCheck(True, redact_text(text), flags)
