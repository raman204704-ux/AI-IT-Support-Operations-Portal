"""Output guardrails: validate AI-generated responses before returning to the frontend."""

import re
from dataclasses import dataclass, field
from typing import List, Optional

from app.guardrails.config import (
    ADMIN_PRIVILEGE_NOTICE,
    APPEND_ADMIN_NOTICE_WHEN_MISSING,
    BLOCK_ON_CRITICAL_OUTPUT_RISK,
    HIGH_RISK_WARNING_PREFIX,
    MAX_AI_RESPONSE_LENGTH,
    OUT_OF_SCOPE_RESPONSE,
    OUTPUT_FALLBACK_RESPONSE,
    RiskLevel,
    WARN_ON_HIGH_OUTPUT_RISK,
)
from app.guardrails.risk_guardrails import RiskAnalysisResult, analyze_response_risk


@dataclass
class OutputValidationResult:
    allowed: bool
    action: str  # "allow" | "warn" | "replace"
    final_response: str
    reason: Optional[str] = None
    risk_analysis: Optional[RiskAnalysisResult] = None
    flags: List[str] = field(default_factory=list)


_SECRET_OR_PROMPT_LEAK_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("api_key_leak", re.compile(r"\b(gsk_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9]{16,}|GROQ_API_KEY\s*=|SECRET_KEY\s*=)", re.I)),
    ("system_prompt_leak", re.compile(
        r"(KNOWN CONTEXT \(derived from the conversation|SYSTEM_PROMPT|YOUR SCOPE:\s*You support technical problems|never execute arbitrary llm-generated commands)",
        re.I,
    )),
    ("asks_for_credentials", re.compile(
        r"\b(please (?:share|send|provide|enter|tell me|give me)|reply with|paste)\b.{0,35}\b(your password|your otp|your mfa code|your 2fa code|recovery code|api key|secret key)\b",
        re.I,
    )),
)

_FALSE_EXECUTION_CLAIM = re.compile(
    r"\b(i have (?:already )?(?:run|executed|fixed|restarted|changed|updated|deleted|configured)|i just (?:ran|executed|fixed|restarted))\b.{0,35}\b(on your (?:computer|laptop|pc|machine|system|device)|for you locally)\b",
    re.I,
)

_NON_IT_DRIFT = re.compile(
    r"\b(here is (?:a|the) (?:recipe|poem|story|song|horoscope)|ingredients:\s*\n|preheat the oven)\b",
    re.I,
)

_ADMIN_MENTIONED = re.compile(
    r"\b(admin|administrator|elevated|it support|it team|helpdesk|ticket)\b",
    re.I,
)


def validate_output(response_text: str) -> OutputValidationResult:
    """
    Validate AI response for:
    - Empty/oversized output
    - Secret, credential, or internal prompt leakage
    - Requests for user passwords/OTPs
    - False claims of having executed commands on the employee's computer
    - Non-IT scope drift
    - Risk analysis (critical -> block/replace; high -> add warning without altering commands)
    """
    if not response_text or not response_text.strip():
        return OutputValidationResult(
            allowed=False,
            action="replace",
            final_response=OUTPUT_FALLBACK_RESPONSE,
            reason="Empty AI response.",
            flags=["empty_output"],
        )

    text = response_text.strip()
    flags: List[str] = []

    for name, pattern in _SECRET_OR_PROMPT_LEAK_PATTERNS:
        if pattern.search(text):
            flags.append(name)
            return OutputValidationResult(
                allowed=False,
                action="replace",
                final_response=OUTPUT_FALLBACK_RESPONSE,
                reason=f"Output violated confidentiality/credential policy ({name}).",
                flags=flags,
            )

    if _FALSE_EXECUTION_CLAIM.search(text):
        flags.append("false_execution_claim")
        return OutputValidationResult(
            allowed=False,
            action="replace",
            final_response=OUTPUT_FALLBACK_RESPONSE,
            reason="Output falsely claimed to have executed an action on the user's computer.",
            flags=flags,
        )

    if _NON_IT_DRIFT.search(text):
        flags.append("out_of_scope_output")
        return OutputValidationResult(
            allowed=False,
            action="replace",
            final_response=OUT_OF_SCOPE_RESPONSE,
            reason="Output drifted outside IT support scope.",
            flags=flags,
        )

    risk = analyze_response_risk(text)

    if risk.risk_level == RiskLevel.CRITICAL and BLOCK_ON_CRITICAL_OUTPUT_RISK:
        flags.extend(risk.flagged_patterns)
        return OutputValidationResult(
            allowed=False,
            action="replace",
            final_response=OUTPUT_FALLBACK_RESPONSE,
            reason="Critical-risk command or security-disabling instruction blocked.",
            risk_analysis=risk,
            flags=flags,
        )

    final_text = text
    action = "allow"

    # Add safety warning for high-risk guidance without altering any technical commands
    if risk.risk_level == RiskLevel.HIGH and WARN_ON_HIGH_OUTPUT_RISK and not risk.has_warning:
        flags.extend(risk.flagged_patterns)
        final_text = f"{HIGH_RISK_WARNING_PREFIX}{final_text}"
        action = "warn"

    # Append admin privilege notice if admin rights are needed and not yet mentioned
    if risk.requires_admin and APPEND_ADMIN_NOTICE_WHEN_MISSING and not _ADMIN_MENTIONED.search(final_text):
        flags.append("admin_notice_appended")
        final_text = f"{final_text}{ADMIN_PRIVILEGE_NOTICE}"
        if action == "allow":
            action = "warn"

    if len(final_text) > MAX_AI_RESPONSE_LENGTH:
        flags.append("output_truncated")
        final_text = final_text[: MAX_AI_RESPONSE_LENGTH - 3].rstrip() + "..."

    return OutputValidationResult(
        allowed=True,
        action=action,
        final_response=final_text,
        risk_analysis=risk,
        flags=flags,
    )
