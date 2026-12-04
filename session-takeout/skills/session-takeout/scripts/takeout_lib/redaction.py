"""Secret redaction applied to every Markdown file and to SUMMARY.md."""

from __future__ import annotations

import re
from typing import Any

CODE_VALUE_RE = re.compile(
    r"^(?:process\.env|os\.environ|os\.getenv|getenv|import\.meta|env\.|\$|this\.|self\.|opts?\.|options\.|config\."
    r"|settings\.|args\.|ctx\.|req\.|props\.|\[REDACTED|(?:true|false|null|none|undefined)$)",
    re.IGNORECASE,
)


def _redact_assignment(match: re.Match[str]) -> str:
    """`NAME=value` where NAME ends in a secret word. Code (env lookups, references, numbers,
    bare identifiers) is left alone so transcripts stay readable; literal values are redacted."""
    name, sep, quote, value = match.groups()
    if (
        CODE_VALUE_RE.match(value)
        or re.fullmatch(r"[A-Za-z_]+(?:\.[A-Za-z_]\w*)+", value)  # this.foo, client.apiKey
        or re.fullmatch(r"[\d_.,:]+", value)
        or re.match(r"[^A-Za-z0-9]", value)  # ++this.pos, !inside: expressions, not secrets
        or (re.fullmatch(r"[A-Za-z_][A-Za-z_\-]*", value) and not re.search(r"PASS|SECRET", name, re.IGNORECASE))
    ):
        return match.group(0)
    return f"{name}{sep}{quote}[REDACTED:secret]{quote}"


REDACTIONS: list[tuple[str, re.Pattern[str], Any]] = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[REDACTED:private-key]"),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), "[REDACTED:anthropic-key]"),
    ("openai-key", re.compile(r"\bsk-(?:proj-|svcacct-|live-|test-)?[A-Za-z0-9_\-]{20,}"), "[REDACTED:api-key]"),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"), "[REDACTED:github-token]"),
    ("gitlab-token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}"), "[REDACTED:gitlab-token]"),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), "[REDACTED:slack-token]"),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED:aws-key]"),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), "[REDACTED:google-key]"),
    ("huggingface-token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"), "[REDACTED:hf-token]"),
    ("npm-token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"), "[REDACTED:npm-token]"),
    ("stripe-key", re.compile(r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}"), "[REDACTED:stripe-key]"),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), "[REDACTED:jwt]"),
    ("bearer", re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-~+/]{20,}=*"), r"\1 [REDACTED:token]"),
    ("url-credentials", re.compile(r"(\b[a-z][a-z0-9+.\-]*://)[^\s:/@]+:[^\s@/]+@"), r"\1[REDACTED:credentials]@"),
    (
        "secret-assignment",
        # The name must END in the secret word: HF_TOKEN, apiKey, "password" — not max_tokens or apiKeyEnv.
        re.compile(
            r"(?i)\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|CREDENTIALS?))\b"
            r"([\"']?\s*[=:]\s*)([\"']?)([^\s\"'`,;(){}\[\]<>]{8,})\3"
        ),
        _redact_assignment,
    ),
]


def redact(text: str, counts: dict[str, int]) -> str:
    for kind, pattern, replacement in REDACTIONS:
        if callable(replacement):
            hits = 0

            def substitute(match: re.Match[str], fn: Any = replacement) -> str:
                nonlocal hits
                new = fn(match)
                hits += new != match.group(0)
                return new

            text = pattern.sub(substitute, text)
            n = hits
        else:
            text, n = pattern.subn(replacement, text)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    return text


def redact_strings(value: Any, counts: dict[str, int]) -> Any:
    """`redact` every string inside a JSON-like value."""
    if isinstance(value, str):
        return redact(value, counts)
    if isinstance(value, list):
        return [redact_strings(v, counts) for v in value]
    if isinstance(value, dict):
        return {k: redact_strings(v, counts) for k, v in value.items()}
    return value
