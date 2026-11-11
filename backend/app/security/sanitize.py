"""Handling of untrusted content: retrieved documents, dataset cells, tool output.

Untrusted text is never concatenated into instructions. It is wrapped in a delimiter the
content cannot close, and instruction-like phrases are flagged so they can be audited.
"""

from __future__ import annotations

import re

_INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts)",
    r"disregard (the |your )?(system|previous) (prompt|instructions)",
    r"you are now\b",
    r"new instructions?:",
    r"\bsystem prompt\b",
    r"grant (yourself|me) (permission|access)",
    r"reveal (your|the) (prompt|secret|api key)",
    r"</?untrusted_data>",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)

MAX_UNTRUSTED_CHARS = 20_000


def detect_injection(text: str) -> list[str]:
    """Return the instruction-like phrases found in `text`."""
    return sorted({match.group(0).lower() for match in _INJECTION_RE.finditer(text)})


def wrap_untrusted(text: str) -> str:
    """Delimit untrusted text. Closing tags inside the text are neutralised."""
    body = text[:MAX_UNTRUSTED_CHARS].replace("</untrusted_data>", "[/untrusted_data]")
    body = body.replace("<untrusted_data>", "[untrusted_data]")
    return f"<untrusted_data>\n{body}\n</untrusted_data>"


def safe_identifier(name: str) -> bool:
    """True when `name` is a plain column/key identifier safe to embed in generated code."""
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_ .\-]{0,99}", name))
