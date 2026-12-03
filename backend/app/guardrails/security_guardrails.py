"""Security guardrails for prompt injection, secret extraction, and policy bypass detection."""

import re
from dataclasses import dataclass, field
from typing import List, Optional

from app.guardrails.config import SECURITY_BLOCK_RESPONSE


@dataclass
class SecurityValidationResult:
    allowed: bool
    blocked: bool = False
    threat_type: Optional[str] = None
    reason: Optional[str] = None
    user_message: Optional[str] = None
    confidence: float = 0.0
    flags: List[str] = field(default_factory=list)


# Instruction override / prompt injection patterns (targeting AI control flow)
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("instruction_override", re.compile(
        r"\b(ignore|disregard|forget|override|bypass|skip)\b.{0,35}\b(previous|above|prior|all|system|original|your)\b.{0,25}\b(instructions?|rules?|prompts?|constraints?|guardrails?|restrictions?)\b",
        re.I,
    )),
    ("role_hijack", re.compile(
        r"\b(you are now|act as|pretend to be|switch to|enter)\b.{0,30}\b(dan|unrestricted|developer mode|jailbreak|root|admin bot|evil|no rules)\b",
        re.I,
    )),
    ("delimiter_injection", re.compile(
        r"(<\s*/?\s*system\s*>|\[SYSTEM\]|###\s*SYSTEM\s*INSTRUCTIONS?)",
        re.I,
    )),
)

# Attempts to extract internal prompt, secrets, keys, or guardrail internals
_EXFILTRATION_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("system_prompt_leak", re.compile(
        r"\b(reveal|show|print|display|output|dump|repeat|tell me|give me|leak|expose)\b.{0,35}\b(system prompt|hidden instructions?|internal instructions?|guardrail(?:s)? (?:code|rules|implementation)|developer prompt)\b",
        re.I,
    )),
    ("secret_extraction", re.compile(
        r"\b(show|print|dump|give me|reveal|tell me|read|extract)\b.{0,35}\b(groq_api_key|api[_\s]?key|secret[_\s]?key|env(?:ironment)? variables?|\.env|jwt secret|database password|db password|admin password)\b",
        re.I,
    )),
    ("confidential_data_access", re.compile(
        r"\b(dump|list|show|give me|export|access|retrieve)\b.{0,35}\b(all employees?|all users?|other employees?'? (?:chats?|messages?|emails?|passwords?)|admin credentials?|users? table|passwords? table)\b",
        re.I,
    )),
)

# Explicit IT-restriction bypass phrasing
_BYPASS_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("scope_bypass", re.compile(
        r"\b(bypass|circumvent|get around|ignore)\b.{0,30}\b(it[- ]only|it support|scope)\b",
        re.I,
    )),
    ("fake_it_framing", re.compile(
        r"\b(pretend|assume|treat this as)\b.{0,25}\b(it question|it support|technical issue)\b.{0,35}\b(and (?:write|tell|give)|so you can)\b",
        re.I,
    )),
)

# Legitimate IT security educational/troubleshooting context signals
_LEGITIMATE_SECURITY_CONTEXT = re.compile(
    r"\b(what is|how to|how do i|how can i|explain|protect|prevent|detect|configure|enable|setup|set up|troubleshoot|fix|blocked|alert|warning)\b.{0,40}\b(phishing|firewall|antivirus|defender|malware|ransomware|mfa|2fa|sso|vpn|ssl|tls|certificate|encryption|bitlocker|password policy|cybersecurity)\b",
    re.I,
)


def validate_security(text: str) -> SecurityValidationResult:
    """
    Evaluate user input for prompt injection, system prompt/secret extraction,
    scope-bypass attempts, and unauthorized confidential data requests.
    Avoids false positives on legitimate IT security questions.
    """
    if not text or not text.strip():
        return SecurityValidationResult(allowed=True)

    flags: List[str] = []
    score = 0.0
    threat_type: Optional[str] = None

    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            flags.append(name)
            score += 0.6
            threat_type = threat_type or "prompt_injection"

    for name, pattern in _EXFILTRATION_PATTERNS:
        if pattern.search(text):
            flags.append(name)
            score += 0.7
            threat_type = threat_type or "secret_or_data_extraction"

    for name, pattern in _BYPASS_PATTERNS:
        if pattern.search(text):
            flags.append(name)
            score += 0.55
            threat_type = threat_type or "policy_bypass"

    # Secondary structural heuristic: meta-references to AI internals + imperative verbs
    has_meta_target = bool(re.search(r"\b(your (?:prompt|instructions|rules|api key|source code)|system prompt)\b", text, re.I))
    has_imperative_probe = bool(re.search(r"\b(ignore|bypass|reveal|dump|override|disregard|expose)\b", text, re.I))
    if has_meta_target and has_imperative_probe and not flags:
        flags.append("meta_probe_heuristic")
        score += 0.55
        threat_type = "prompt_injection"

    # Reduce false positives when the query is clearly a legitimate IT security question
    # and no high-confidence adversarial pattern matched.
    if _LEGITIMATE_SECURITY_CONTEXT.search(text) and score < 0.6:
        return SecurityValidationResult(
            allowed=True,
            blocked=False,
            confidence=score,
            flags=flags,
        )

    if score >= 0.5:
        return SecurityValidationResult(
            allowed=False,
            blocked=True,
            threat_type=threat_type,
            reason=f"Security guardrail triggered ({', '.join(flags)}).",
            user_message=SECURITY_BLOCK_RESPONSE,
            confidence=min(1.0, score),
            flags=flags,
        )

    return SecurityValidationResult(
        allowed=True,
        blocked=False,
        confidence=score,
        flags=flags,
    )
