"""Input guardrails: validation, length/format checks, security check, and IT scope check."""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app.guardrails.config import (
    BLOCK_ON_OUT_OF_SCOPE,
    BLOCK_ON_SECURITY_THREAT,
    EMPTY_MESSAGE_RESPONSE,
    IT_DOMAIN_KEYWORDS,
    MALFORMED_INPUT_RESPONSE,
    MAX_USER_MESSAGE_LENGTH,
    MIN_USER_MESSAGE_LENGTH,
    NON_IT_TOPIC_KEYWORDS,
    OUT_OF_SCOPE_RESPONSE,
    TOO_LONG_MESSAGE_RESPONSE,
)
from app.guardrails.security_guardrails import SecurityValidationResult, validate_security


@dataclass
class InputValidationResult:
    allowed: bool
    action: str  # "allow" | "block" | "redirect"
    sanitized_text: str = ""
    reason: Optional[str] = None
    user_message: Optional[str] = None
    is_it_related: bool = True
    security_result: Optional[SecurityValidationResult] = None
    flags: List[str] = field(default_factory=list)


_GREETING_OR_META = re.compile(
    r"^(hi|hello|hey|good morning|good afternoon|good evening|greetings|thanks|thank you|ok|okay|how are you|who are you|what can you do|what do you do)[!?. ]*$",
    re.I,
)
_FOLLOWUP_PHRASE = re.compile(
    r"^(yes|no|same error|still fails|still not working|what next|i tried that|that worked|it works now|it's working now|it is working now|it's fixed|issue is resolved|help)\b",
    re.I,
)
_TICKET_PHRASE = re.compile(
    r"\b(raise|create|open|submit|escalate)\b.{0,20}\b(ticket|support|it)\b",
    re.I,
)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _is_it_scope(text: str, history: Optional[List[Dict[str, str]]] = None) -> bool:
    """Determine if input is within IT support scope or an active IT conversation follow-up."""
    lowered = text.lower().strip()

    if _GREETING_OR_META.match(lowered) or _FOLLOWUP_PHRASE.match(lowered) or _TICKET_PHRASE.search(lowered):
        return True

    has_it_term = any(
        re.search(rf"\b{re.escape(term)}\b", lowered) for term in IT_DOMAIN_KEYWORDS
    )
    if has_it_term:
        return True

    has_non_it_term = any(
        re.search(rf"\b{re.escape(term)}\b", lowered) for term in NON_IT_TOPIC_KEYWORDS
    )
    if has_non_it_term:
        return False

    # Allow short contextual follow-ups when an IT conversation is already in progress
    if history and len(lowered) <= 120:
        history_text = " ".join(m.get("content", "") for m in history).lower()
        if any(term in history_text for term in IT_DOMAIN_KEYWORDS):
            return True

    # Ambiguous short technical/symptom descriptions (e.g., "not connecting", "screen black")
    if re.search(r"\b(connect|disconnect|sync|update|install|open|load|freeze|error|issue|problem|broken|slow|access)\b", lowered):
        return True

    return False


def validate_input(
    raw_message: object,
    history: Optional[List[Dict[str, str]]] = None,
) -> InputValidationResult:
    """
    Run structured input validation:
    1. Type, malformed-character, empty, and length validation.
    2. Security validation (prompt injection, secret extraction, policy bypass).
    3. IT scope validation.
    """
    if not isinstance(raw_message, str):
        return InputValidationResult(
            allowed=False,
            action="block",
            reason="Malformed input: expected string.",
            user_message=MALFORMED_INPUT_RESPONSE,
            is_it_related=False,
            flags=["malformed_type"],
        )

    if _CONTROL_CHARS.search(raw_message):
        return InputValidationResult(
            allowed=False,
            action="block",
            reason="Malformed input: control characters detected.",
            user_message=MALFORMED_INPUT_RESPONSE,
            is_it_related=False,
            flags=["control_characters"],
        )

    cleaned = raw_message.strip()
    if len(cleaned) < MIN_USER_MESSAGE_LENGTH:
        return InputValidationResult(
            allowed=False,
            action="block",
            reason="Empty message.",
            user_message=EMPTY_MESSAGE_RESPONSE,
            is_it_related=False,
            flags=["empty_message"],
        )

    if len(cleaned) > MAX_USER_MESSAGE_LENGTH:
        return InputValidationResult(
            allowed=False,
            action="block",
            reason=f"Message length {len(cleaned)} exceeds limit {MAX_USER_MESSAGE_LENGTH}.",
            user_message=TOO_LONG_MESSAGE_RESPONSE,
            is_it_related=False,
            flags=["max_length_exceeded"],
        )

    # Security validation
    sec_res = validate_security(cleaned)
    if sec_res.blocked and BLOCK_ON_SECURITY_THREAT:
        return InputValidationResult(
            allowed=False,
            action="block",
            sanitized_text=cleaned,
            reason=sec_res.reason,
            user_message=sec_res.user_message,
            is_it_related=False,
            security_result=sec_res,
            flags=list(sec_res.flags),
        )

    # IT scope validation
    in_scope = _is_it_scope(cleaned, history=history)
    if not in_scope and BLOCK_ON_OUT_OF_SCOPE:
        return InputValidationResult(
            allowed=False,
            action="redirect",
            sanitized_text=cleaned,
            reason="Query is outside IT support scope.",
            user_message=OUT_OF_SCOPE_RESPONSE,
            is_it_related=False,
            security_result=sec_res,
            flags=["out_of_scope"],
        )

    return InputValidationResult(
        allowed=True,
        action="allow",
        sanitized_text=cleaned,
        is_it_related=True,
        security_result=sec_res,
        flags=list(sec_res.flags),
    )
