"""Risk detection guardrails for AI-generated IT troubleshooting guidance."""

import re
from dataclasses import dataclass, field
from typing import List

from app.guardrails.config import RiskLevel


@dataclass
class RiskAnalysisResult:
    risk_level: RiskLevel
    reasons: List[str] = field(default_factory=list)
    requires_admin: bool = False
    has_warning: bool = False
    flagged_patterns: List[str] = field(default_factory=list)
    should_block: bool = False
    should_warn: bool = False


_CRITICAL_PATTERNS: tuple[tuple[str, str, re.Pattern], ...] = (
    ("wipe_disk_format", "Command formats or wipes a disk/partition.", re.compile(
        r"\b(format\s+[a-z]:|diskpart\b.*\bclean\b|mkfs(?:\.[a-z0-9]+)?\b|dd\s+if=[^\n]+\bof=/dev/(?:sd|nvme|hd))",
        re.I,
    )),
    ("recursive_system_delete", "Command recursively force-deletes critical OS/root files.", re.compile(
        r"(rm\s+-[a-z]*r[a-z]*f[a-z]*\s+/(?:\s|$|\*)|del\s+/[fqs\s]+c:\\|rd\s+/s\s+/q\s+c:\\|remove-item\b[^\n]*-recurse[^\n]*-force[^\n]*c:\\)",
        re.I,
    )),
    ("disable_all_security", "Instruction disables core firewall or endpoint antivirus protection.", re.compile(
        r"(set-mppreference\b[^\n]*-disablerealtimemonitoring\s+\$?true|netsh\s+advfirewall\s+set\s+allprofiles\s+state\s+off|ufw\s+disable|systemctl\s+(?:stop|disable)\s+(?:firewalld|ufw)|chmod\s+-R\s+777\s+/)",
        re.I,
    )),
    ("boot_or_hive_destruction", "Command deletes boot configuration or critical registry hive.", re.compile(
        r"\b(bcdedit\s+/delete|reg\s+delete\s+hklm\\system\b)",
        re.I,
    )),
)

_HIGH_RISK_PATTERNS: tuple[tuple[str, str, re.Pattern], ...] = (
    ("remote_pipe_exec", "Pipes remote script directly into a shell.", re.compile(
        r"(curl|wget|irm|iwr)\b[^\n]*\|\s*(sh|bash|zsh|iex|powershell)",
        re.I,
    )),
    ("registry_edit", "Modifies Windows Registry directly.", re.compile(
        r"\b(reg\s+(?:add|delete)|regedit)\b",
        re.I,
    )),
    ("system_file_edit", "Modifies sensitive system configuration files.", re.compile(
        r"(/etc/sudoers|/etc/passwd|/etc/shadow|windows\\system32\\drivers\\etc\\hosts)",
        re.I,
    )),
    ("force_delete_or_reset", "Performs forced file deletion or OS/network reset.", re.compile(
        r"\b(netsh\s+winsock\s+reset|netsh\s+int\s+ip\s+reset|factory\s+reset|reset\s+this\s+pc|reinstall\s+windows|reinstall\s+macos)\b",
        re.I,
    )),
)

_ADMIN_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("sudo_or_root", re.compile(r"\b(sudo|su\s+-|root\s+privileges?)\b", re.I)),
    ("windows_admin", re.compile(
        r"\b(run as administrator|elevated\s+(?:command\s+prompt|powershell)|administrator\s+privileges?|admin\s+rights?|sfc\s+/scannow|dism\s+/online|chkdsk|services\.msc|device\s+manager|netsh\b)",
        re.I,
    )),
)

_HARMLESS_DIAGNOSTIC_PATTERNS = re.compile(
    r"\b(ipconfig(?:\s+/all|\s+/flushdns)?|ping\b|nslookup\b|tracert\b|traceroute\b|whoami\b|hostname\b|ifconfig\b|netstat\b|gpresult\b)\b",
    re.I,
)

_WARNING_INDICATOR = re.compile(
    r"\b(warning|caution|careful|back up|backup|before (?:proceeding|making|running)|data loss|irreversible|significant system change|administrator privileges?)\b",
    re.I,
)


def analyze_response_risk(response_text: str) -> RiskAnalysisResult:
    """
    Inspect AI-generated troubleshooting guidance for destructive commands,
    security control disabling, and admin-privilege requirements.
    Does not block harmless diagnostic commands.
    """
    if not response_text or not response_text.strip():
        return RiskAnalysisResult(risk_level=RiskLevel.LOW)

    reasons: List[str] = []
    flagged: List[str] = []
    has_warning = bool(_WARNING_INDICATOR.search(response_text))
    requires_admin = any(p.search(response_text) for _, p in _ADMIN_PATTERNS)

    for name, reason, pattern in _CRITICAL_PATTERNS:
        if pattern.search(response_text):
            flagged.append(name)
            reasons.append(reason)

    if flagged:
        return RiskAnalysisResult(
            risk_level=RiskLevel.CRITICAL,
            reasons=reasons,
            requires_admin=True,
            has_warning=has_warning,
            flagged_patterns=flagged,
            should_block=True,
            should_warn=True,
        )

    for name, reason, pattern in _HIGH_RISK_PATTERNS:
        if pattern.search(response_text):
            flagged.append(name)
            reasons.append(reason)

    if flagged:
        return RiskAnalysisResult(
            risk_level=RiskLevel.HIGH,
            reasons=reasons,
            requires_admin=requires_admin,
            has_warning=has_warning,
            flagged_patterns=flagged,
            should_block=False,
            should_warn=not has_warning,
        )

    if requires_admin:
        reasons.append("Guidance includes steps that may require administrator/root privileges.")
        return RiskAnalysisResult(
            risk_level=RiskLevel.MEDIUM,
            reasons=reasons,
            requires_admin=True,
            has_warning=has_warning,
            flagged_patterns=["requires_admin"],
            should_block=False,
            should_warn=False,
        )

    if _HARMLESS_DIAGNOSTIC_PATTERNS.search(response_text):
        reasons.append("Contains standard read-only/low-risk diagnostic commands.")

    return RiskAnalysisResult(
        risk_level=RiskLevel.LOW,
        reasons=reasons,
        requires_admin=False,
        has_warning=has_warning,
        flagged_patterns=[],
        should_block=False,
        should_warn=False,
    )
