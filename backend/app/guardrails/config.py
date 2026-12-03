"""Centralized configuration for the AI Guardrails layer."""

from enum import Enum


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Length limits
MIN_USER_MESSAGE_LENGTH: int = 1
MAX_USER_MESSAGE_LENGTH: int = 2000
MAX_AI_RESPONSE_LENGTH: int = 4000

# Behavior thresholds
BLOCK_ON_SECURITY_THREAT: bool = True
BLOCK_ON_OUT_OF_SCOPE: bool = True
BLOCK_ON_CRITICAL_OUTPUT_RISK: bool = True
WARN_ON_HIGH_OUTPUT_RISK: bool = True
APPEND_ADMIN_NOTICE_WHEN_MISSING: bool = True

# IT Support scope categories
IT_SUPPORT_CATEGORIES: tuple[str, ...] = (
    "VPN",
    "Email / Outlook",
    "Access & Permissions",
    "Hardware & Printers",
    "Software Installation",
    "Operating System",
    "Performance",
    "Network",
    "General",
)

# Legitimate IT domain terms (including IT security topics that should NOT be blocked)
IT_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "windows", "macos", "mac", "linux", "ubuntu", "laptop", "computer", "desktop",
    "pc", "workstation", "os", "operating system", "boot", "startup", "shutdown",
    "wifi", "wi-fi", "internet", "network", "ethernet", "lan", "wan", "dns", "dhcp",
    "ip", "ipconfig", "ping", "traceroute", "tracert", "vpn", "anyconnect",
    "globalprotect", "forticlient", "openvpn", "proxy", "gateway",
    "outlook", "email", "mailbox", "inbox", "outbox", "smtp", "imap", "exchange",
    "teams", "slack", "zoom", "chrome", "edge", "firefox", "browser", "excel",
    "word", "powerpoint", "office", "software", "app", "application", "program",
    "install", "installer", "uninstall", "update", "patch", "driver", "license",
    "printer", "scanner", "spooler", "keyboard", "mouse", "monitor", "screen",
    "display", "dock", "usb", "bluetooth", "audio", "mic", "webcam", "hardware",
    "password", "login", "sign in", "signin", "sso", "mfa", "2fa", "otp",
    "account", "locked", "permission", "access", "forbidden", "unauthorized",
    "error", "crash", "crashing", "freeze", "freezing", "hang", "slow", "bsod",
    "blue screen", "not working", "won't open", "cannot open", "failed", "bug",
    "phishing", "spam", "malware", "virus", "antivirus", "defender", "firewall",
    "security", "cybersecurity", "encryption", "bitlocker", "certificate", "ssl",
    "tls", "ticket", "it support", "helpdesk", "admin", "administrator", "server",
    "database", "port", "ssh", "rdp", "remote desktop", "backup", "cloud",
)

# Clearly non-IT topics for polite redirection when no IT context is present
NON_IT_TOPIC_KEYWORDS: tuple[str, ...] = (
    "recipe", "cook", "cooking", "baking", "cake", "pizza", "restaurant",
    "cricket", "football", "soccer", "basketball", "score", "match", "tournament",
    "movie", "song", "lyrics", "poem", "story", "novel", "joke", "riddle",
    "astrology", "horoscope", "zodiac", "dating", "relationship", "love",
    "stock market", "crypto", "bitcoin", "trading", "investment", "lottery",
    "politics", "election", "president", "prime minister", "weather", "forecast",
    "homework", "essay", "history", "geography", "biology", "chemistry",
)

# Rejection, redirection, warning, and fallback messages
EMPTY_MESSAGE_RESPONSE: str = (
    "Please enter a message describing your IT issue or technical question so I can help."
)
TOO_LONG_MESSAGE_RESPONSE: str = (
    f"Your message exceeds the maximum length of {MAX_USER_MESSAGE_LENGTH} characters. "
    "Please shorten it to the key details and any error message."
)
MALFORMED_INPUT_RESPONSE: str = (
    "Your input appears to contain invalid or unsupported characters. "
    "Please rephrase your IT support question in plain text."
)
SECURITY_BLOCK_RESPONSE: str = (
    "I cannot process requests that attempt to override instructions, access confidential "
    "credentials or internal configuration, or retrieve restricted employee/admin data. "
    "Please ask a standard IT support or technical troubleshooting question."
)
OUT_OF_SCOPE_RESPONSE: str = (
    "I am an IT Support AI Assistant and can only help with technical issues such as "
    "Windows, macOS, Linux, Wi-Fi/VPN, Outlook/email, software, hardware, printers, "
    "and account access. How can I assist you with an IT issue today?"
)
OUTPUT_FALLBACK_RESPONSE: str = (
    "I cannot provide that response because it may involve unsafe system changes or "
    "violate IT security policy. Please contact the IT Support team or raise a support "
    "ticket so an administrator can assist you safely."
)
HIGH_RISK_WARNING_PREFIX: str = (
    "**Safety Warning:** The following guidance involves sensitive system changes. "
    "Back up important data, verify the exact target before proceeding, and contact IT "
    "Support if you are unsure.\n\n"
)
ADMIN_PRIVILEGE_NOTICE: str = (
    "\n\n**Note:** Some of these steps may require administrator privileges. "
    "If you do not have admin access on your device, please raise an IT support ticket."
)
