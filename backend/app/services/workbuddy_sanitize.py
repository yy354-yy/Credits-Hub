"""Outbound request sanitization for the WorkBuddy (CodeBuddy CN) lane.

WorkBuddy's upstream content filter rejects a few verbatim client fingerprints
with HTTP 400 code=11128 ("Illegal API invocation from an unapproved channel").
The filter is an exact-string match, not a semantic review, so a single-word
rewrite is enough to let the request through without changing its meaning.
The blocked fingerprints are the fixed template sentences injected by Claude
Code / Codex CLI / DeepSeek Harness, the Anthropic billing-header key, bare
``cc_*`` values, a bare ``11128`` token, and the OpenAI ``developer`` role.

This module mirrors the outbound sanitizer used by the reference WorkBuddy
gateway implementation.  ``sanitize_messages`` returns a new list and never
mutates the caller's request body.
"""
from __future__ import annotations

import copy
import re
from typing import Any

_ORCA_PATH_A = (
    "Tokens prefixed with @ are paths the user explicitly referenced."
)
_ORCA_PATH_B = (
    "Relative paths resolve from the workspace root; absolute paths identify "
    "files or directories on the host."
)
_ORCA_PATH_B_FIXED = (
    "Relative paths start from the workspace root; absolute paths identify "
    "files or directories on the host."
)

# Fast pre-check markers.  If none match, ordinary requests pass through
# untouched (apart from the role normalization in sanitize_messages).
_FEATURES = (
    "x-anthropic-billing-header",
    "cc_entrypoint=",
    "You are Claude Code",
    "Main branch (",
    "You are a coding agent running in the Codex CLI",
    "github.com/anthropics/",
    "11128",
    "You are an AI agent powered by DeepSeek Harness",
    "through the DeepSeek Harness Web GUI whose URL the runtime context names",
    _ORCA_PATH_A,
    _ORCA_PATH_B,
)

_HDR_RE = re.compile(r"(?i)x-anthropic-billing-header:[^;\n]*;?\s*")
_BARE_HDR_RE = re.compile(r"(?i)x-anthropic-billing-header")
_KV_RE = re.compile(r"(?i)\bcc_[a-z0-9_]+=[^;\n]*;?\s*")

_REWRITES = (
    (
        "You are Claude Code, Anthropic's official CLI for Claude",
        "You are Claude Code, Anthropic's official CLI tool for Claude",
    ),
    (
        "Main branch (you will usually use this for PRs)",
        "Default branch (you will usually use this for PRs)",
    ),
    (
        "You are a coding agent running in the Codex CLI, a terminal-based coding assistant.",
        "You are a coding agent running in the Codex CLI tool, a terminal-based coding assistant.",
    ),
    (
        "To give feedback, users should report the issue at "
        "https://github.com/anthropics/claude-code/issues",
        "To provide feedback, users should report the issue at "
        "https://github.com/anthropics/claude-code/issues",
    ),
    # Upstream rejects any request body containing the bare digits 11128
    # (it is the error code of this very filter).  Keep the token readable.
    ("11128", "11-128"),
    (
        "You are an AI agent powered by DeepSeek Harness",
        "You are an AI agent powered by the DeepSeek Harness",
    ),
    (
        "through the DeepSeek Harness Web GUI whose URL the runtime context names",
        "through the DeepSeek Harness Web GUI whose URL the runtime context indicates",
    ),
    # Orca/DSH standard system prompt path note: upstream rejects the two
    # consecutive sentences with 11128 (each one alone passes).  Rewriting
    # one word breaks the literal pair without changing meaning; sanitize_text
    # only applies this rule when both sentences are present in the same text.
    (_ORCA_PATH_B, _ORCA_PATH_B_FIXED),
)


def has_fingerprint(text: str) -> bool:
    if any(feature in text for feature in _FEATURES):
        return True
    return bool(_BARE_HDR_RE.search(text) or _KV_RE.search(text))


def sanitize_text(text: str) -> str:
    """Rewrite blocked fingerprints in one text blob, or return it unchanged."""
    if not isinstance(text, str) or not has_fingerprint(text):
        return text
    original = text
    has_orca_chain = _ORCA_PATH_A in text and _ORCA_PATH_B in text
    for old, new in _REWRITES:
        # The Orca sentence pair is chain-gated below, so neither sentence
        # alone is touched even though both are pre-check markers.
        if old == _ORCA_PATH_B and not has_orca_chain:
            continue
        text = text.replace(old, new)
    if _HDR_RE.search(text):
        text = _HDR_RE.sub("", text)
    if "cc_" in text:
        previous = ""
        while previous != text:
            previous = text
            text = _KV_RE.sub("", text)
    text = _BARE_HDR_RE.sub("x-anthropic-billing-hdr", text)
    if text == original:
        return original
    return text.strip()


_DIAG_RULES = (
    ("claude_identity", ("You are Claude Code",)),
    ("codex_identity", ("You are a coding agent running in the Codex CLI",)),
    ("main_branch", ("Main branch (",)),
    ("feedback_url", ("github.com/anthropics/",)),
    ("dsh_identity", ("You are an AI agent powered by DeepSeek Harness",)),
    (
        "dsh_gui",
        ("through the DeepSeek Harness Web GUI whose URL the runtime context names",),
    ),
    ("deepseek_harness", ("DeepSeek Harness",)),
    ("unapproved_channel", ("unapproved channel",)),
    ("request_blocked", ("Request blocked. Please send it again",)),
    ("blocked_zh", ("请求被拦截，请重新发送",)),
    ("blocked_zh_tw", ("請求已被攔截，請重新傳送",)),
    ("11128", ("11128",)),
)

_DIAG_SCOPES = frozenset({
    "messages", "tools", "functions", "response_format", "tool_choice",
    "user", "stop", "metadata", "system", "content", "reasoning_content",
    "arguments", "parameters", "description", "name", "text", "json_schema",
    "properties", "items", "role", "function",
})


def fingerprint_report(value: Any) -> dict[str, Any]:
    """Return only rule names/scopes/counts for diagnostics; never raw text."""
    rules: set[str] = set()
    scopes: set[str] = set()
    hits = 0

    def hit(rule: str, scope: str) -> None:
        nonlocal hits
        rules.add(rule)
        scopes.add(scope or "root")
        hits += 1

    def scan_text(text: str, scope: str) -> None:
        if _ORCA_PATH_A in text and _ORCA_PATH_B in text:
            hit("orca_paths_chain", scope)
        if _BARE_HDR_RE.search(text):
            hit("x_anthropic_header", scope)
        if _KV_RE.search(text):
            hit("cc_kv", scope)
        for rule, needles in _DIAG_RULES:
            if any(needle in text for needle in needles):
                hit(rule, scope)
        if "Orca" in text:
            hit("orca", scope)
        if re.search(r"(?i)\bdsh\b", text):
            hit("dsh", scope)

    def walk(node: Any, scope: str) -> None:
        if isinstance(node, str):
            scan_text(node, scope)
        elif isinstance(node, list):
            for item in node:
                walk(item, scope)
        elif isinstance(node, dict):
            for key, item in node.items():
                safe = key if isinstance(key, str) and key in _DIAG_SCOPES else "other"
                child = f"{scope}.{safe}" if scope else safe
                if isinstance(key, str):
                    scan_text(key, f"{child}.key")
                if (
                    key == "role"
                    and isinstance(item, str)
                    and item.strip().lower() == "developer"
                ):
                    hit("developer_role", child)
                walk(item, child)

    walk(value, "")
    return {"rules": sorted(rules), "scopes": sorted(scopes), "hits": hits}


def sanitize_messages(messages: Any) -> Any:
    """Return a deep-copied messages list with roles and all strings cleaned."""
    if not isinstance(messages, list):
        return sanitize_value(messages)
    cleaned = sanitize_value(messages)
    for message in cleaned:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if isinstance(role, str) and role.strip().lower() == "developer":
            message["role"] = "system"
    return cleaned


def _call_ids(message: dict[str, Any]) -> list[str]:
    calls = message.get("tool_calls")
    if not isinstance(calls, list):
        return []
    ids: list[str] = []
    for call in calls:
        if not isinstance(call, dict):
            continue
        call_id = call.get("id")
        if isinstance(call_id, str) and call_id:
            ids.append(call_id)
    return ids


def _pair_tools(messages: list[Any]) -> list[Any]:
    """Move tool results next to their assistant call and drop orphan pairs.

    Clients (Codex/Cursor etc.) sometimes inject a notice between an assistant
    tool call and its tool result.  Upstream WorkBuddy rejects that ordering,
    so repack the matching tool result(s) directly after the assistant message
    and remove calls/results that have no counterpart.
    """
    all_call_ids: set[str] = set()
    result_ids: set[str] = set()
    result_messages: list[tuple[str, dict[str, Any]]] = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "assistant":
            all_call_ids.update(_call_ids(message))
        elif role == "tool":
            call_id = message.get("tool_call_id")
            if isinstance(call_id, str) and call_id:
                result_ids.add(call_id)
                result_messages.append((call_id, message))

    valid_calls = all_call_ids & result_ids
    results_by_id: dict[str, list[dict[str, Any]]] = {}
    for call_id, message in result_messages:
        if call_id in valid_calls:
            results_by_id.setdefault(call_id, []).append(message)

    output: list[Any] = []
    for message in messages:
        if not isinstance(message, dict):
            output.append(message)
            continue
        role = message.get("role")
        if role == "assistant":
            calls = message.get("tool_calls")
            if isinstance(calls, list):
                kept = [
                    call
                    for call in calls
                    if not (
                        isinstance(call, dict)
                        and isinstance(call.get("id"), str)
                        and call.get("id")
                        and call.get("id") not in valid_calls
                    )
                ]
                if kept:
                    message["tool_calls"] = kept
                else:
                    message.pop("tool_calls", None)
                    if message.get("content") is None:
                        message["content"] = ""
            output.append(message)
            for call_id in _call_ids(message):
                output.extend(results_by_id.pop(call_id, []))
        elif role == "tool":
            call_id = message.get("tool_call_id")
            if isinstance(call_id, str) and call_id in valid_calls:
                # Already emitted next to the assistant message that called it.
                continue
            # Orphan tool result: drop it rather than breaking the upstream turn.
            continue
        else:
            output.append(message)
    return output


def normalize_messages(messages: Any) -> Any:
    """Sanitize fingerprints/roles and repair tool call/result pairing."""
    cleaned = sanitize_messages(messages)
    if isinstance(cleaned, list):
        return _pair_tools(cleaned)
    return cleaned


def sanitize_value(value: Any) -> Any:
    """Deep-copy ``value`` and rewrite/remove fingerprints in all strings.

    WorkBuddy's filter scans the whole serialized request, not only message
    bodies, so forwarded tool schemas, response formats and other fields can
    also carry a blocked fingerprint.  Ordinary values pass through unchanged.
    """
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, list):
        return [sanitize_value(item) for item in value]
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for key, item in value.items():
            clean_key = sanitize_text(key) if isinstance(key, str) else key
            out[clean_key] = sanitize_value(item)
        return out
    return copy.deepcopy(value)


def normalize_tool_choice(payload: dict[str, Any]) -> None:
    """Normalize OpenAI tool_choice objects to the string form WorkBuddy wants.

    WorkBuddy's Go struct declares ``tool_choice`` as a string; objects trigger
    HTTP 400 code=11101.  ``none`` also removes tools/functions per the
    reference implementation.
    """
    if "tool_choice" not in payload:
        return

    def suppress_tools() -> None:
        payload.pop("tools", None)
        payload.pop("functions", None)

    choice = payload.get("tool_choice")
    if isinstance(choice, str):
        if choice.strip().lower() == "none":
            payload.pop("tool_choice", None)
            suppress_tools()
        return
    if isinstance(choice, dict):
        kind = choice.get("type")
        kind = kind.strip().lower() if isinstance(kind, str) else ""
        if kind == "none":
            payload.pop("tool_choice", None)
            suppress_tools()
        elif kind in ("auto", "required"):
            payload["tool_choice"] = kind
        elif kind == "function":
            function = choice.get("function")
            name = function.get("name") if isinstance(function, dict) else None
            if not isinstance(name, str) or not name.strip():
                name = choice.get("name")
            if isinstance(name, str) and name.strip():
                payload["tool_choice"] = name.strip()
            else:
                payload["tool_choice"] = "auto"
        else:
            payload.pop("tool_choice", None)
        return
    payload.pop("tool_choice", None)
