import logging
import re
import datetime
from typing import Dict, Any, List

from langgraph.graph import StateGraph, END
from sqlalchemy.orm import Session

from app.config import settings
from app.guardrails import RiskLevel, validate_input, validate_output
from app.models import Message, Conversation, ConversationStatus, KnowledgeBaseEntry
from app.workflow.state import AgentState

logger = logging.getLogger(__name__)


CATEGORY_KEYWORDS = {
    "VPN": ("vpn", "anyconnect", "forticlient", "openvpn", "globalprotect"),
    "Email / Outlook": ("outlook", "email", "mailbox", "outbox", "inbox", "email sync"),
    "Access & Permissions": ("password", "login", "locked", "sso", "mfa", "2fa", "permission", "access denied", "forbidden"),
    "Hardware & Printers": ("printer", "print", "scanner", "keyboard", "mouse", "monitor", "dock", "laptop screen"),
    "Software Installation": ("install", "installer", "software center", "license", "app crash", "application crash", "crashes", "crashing", "freezes", "not opening", "won't open"),
    "Operating System": ("windows update", "macos", "blue screen", "bsod", "operating system", "os update", "boot", "startup"),
    "Performance": ("slow computer", "computer is slow", "laptop is slow", "running slowly", "slow startup", "high cpu", "high memory"),
    "Network": ("wifi", "wi-fi", "internet", "dns", "ping", "lan", "network", "ethernet", "connection"),
}


def _classify(text: str) -> str:
    lowered = text.lower()
    # Specific application/service categories take precedence over generic connection terms.
    for category in ("VPN", "Email / Outlook", "Access & Permissions", "Hardware & Printers", "Software Installation", "Operating System", "Performance", "Network"):
        if any(term in lowered for term in CATEGORY_KEYWORDS[category]):
            return category
    return "General"


def _history_text(history: List[Dict[str, str]]) -> str:
    return "\n".join(
        f"{msg.get('sender', 'user').capitalize()}: {msg.get('content', '')}"
        for msg in history
    )


def _attempted_steps(history: List[Dict[str, str]]) -> List[str]:
    attempts: List[str] = []
    explicit_attempt = re.compile(
        r"\b(i (?:already )?(?:tried|did|ran|completed|checked)|i have (?:tried|checked)|after (?:trying|doing)|i followed)\b",
        re.I,
    )
    failed_feedback = re.compile(r"\b(that didn't work|that did not work|still not working|same error|no change)\b", re.I)
    for msg in history:
        if msg.get("sender") != "user":
            continue
        content = msg.get("content", "").strip()
        if explicit_attempt.search(content):
            attempts.append(content)
        elif failed_feedback.search(content):
            attempts.append(f"Employee reports the previous suggestion did not resolve it: {content}")
    return attempts[-10:]


def _recommended_steps(history: List[Dict[str, str]]) -> List[str]:
    steps: List[str] = []
    for msg in history:
        if msg.get("sender") != "assistant":
            continue
        for line in msg.get("content", "").splitlines():
            cleaned = re.sub(r"^\s*(?:\d+[.)]|[-*])\s*", "", line).strip()
            if cleaned and cleaned != line.strip() and cleaned not in steps:
                steps.append(cleaned)
    return steps[-12:]


def _classify_intent(query: str) -> str:
    normalized = re.sub(r"[^a-z0-9' ]", "", query.lower()).strip()
    if re.fullmatch(r"(hi|hello|hey|good morning|good afternoon|good evening|greetings)( there)?", normalized):
        return "greeting"
    if any(phrase in normalized for phrase in (
        "its working now", "it is working now", "works now", "its fixed", "it is fixed",
        "problem is solved", "issue is resolved", "everything is working", "that worked",
    )):
        return "resolution_confirmation"
    if any(phrase in normalized for phrase in (
        "raise a ticket", "create a ticket", "open a ticket", "contact it", "talk to it",
        "speak to it", "human support", "it support ticket", "escalate this",
    )):
        return "ticket_request"
    if any(phrase in normalized for phrase in (
        "how are you", "who are you", "what can you do", "what do you do",
    )):
        return "general_conversation"
    if normalized in ("yes", "no", "same error", "still fails", "what next", "i tried that") or normalized.startswith(("yes ", "no ", "it says ", "still ", "that didn't work", "that did not work", "i already tried", "i tried that")):
        return "follow_up"
    if normalized.startswith(("what is ", "what does ", "how does ", "can you explain ")) and not any(
        term in normalized for term in ("not working", "failed", "error", "broken", "can't", "cannot")
    ):
        if any(term in normalized for term in (
            "windows", "macos", "linux", "computer", "laptop", "wifi", "wi-fi", "vpn",
            "outlook", "email", "printer", "network", "software", "hardware", "password",
            "mfa", "security", "operating system", "it support",
        )):
            return "general_conversation"
        return "out_of_scope"
    if any(term in normalized for term in (
        "windows", "macos", "mac ", "linux", "ubuntu", "operating system", "desktop",
        "wifi", "wi-fi", "vpn", "outlook", "email", "printer", "laptop", "computer",
        "monitor", "screen", "display", "keyboard", "mouse", "hardware", "browser",
        "teams", "slack", "zoom", "excel", "word", "application", "software",
        "login", "error", "not working", "crash", "install", "network", "access",
        "connection", "boot", "slow", "frozen", "freezing", "security",
    )):
        return "it_support"
    return "unclear" if normalized in ("help", "something is wrong", "its broken", "it's broken", "not sure") else "out_of_scope"


def process_query_node(state: AgentState) -> Dict[str, Any]:
    query = state.get("query", "").strip()
    history = state.get("history", [])
    context = _history_text(history)
    combined = f"{context}\nEmployee: {query}"
    employee_context = " ".join([m.get("content", "") for m in history if m.get("sender") == "user"] + [query])
    category = _classify(combined)
    if category == "General":
        category = _classify(query)
    issue_intent = _classify_intent(query)
    if (
        issue_intent in ("out_of_scope", "unclear")
        and category != "General"
        and history
        and history[-1].get("sender") == "assistant"
        and len(query) <= 100
        and re.search(r"\b(yes|no|it|they|that|same|works|worked|fails|failed|correct|tried|checked|connected|disconnected|error|started|after|before)\b", query, re.I)
    ):
        issue_intent = "follow_up"
    if issue_intent in ("greeting", "general_conversation"):
        category = "General"

    # Preserve the first problem statement across short follow-up messages.
    original_problem = next(
        (
            m.get("content", "") for m in history
            if m.get("sender") == "user"
            and _classify_intent(m.get("content", "")) in ("it_support", "unclear")
        ),
        query if issue_intent in ("it_support", "unclear") else "",
    )
    app_names = (
        "Outlook", "Microsoft Teams", "Slack", "GlobalProtect", "Cisco AnyConnect",
        "FortiClient", "Chrome", "Edge", "Excel", "Word", "Windows", "macOS",
    )
    app_text = employee_context
    affected_application = next(
        (name for name in app_names if name.lower() in app_text.lower()), ""
    )
    operating_system = next(
        (name for name in ("Windows", "macOS", "Linux", "Ubuntu") if name.lower() in app_text.lower()),
        "",
    )
    error_match = re.search(r"(?:error(?: message| code)?\s*[:=]?\s*|['\"])([^\n'\"]{3,120})", employee_context, re.I)
    return {
        "category": category,
        "issue_intent": issue_intent,
        "original_problem": original_problem,
        "affected_application": affected_application,
        "operating_system": operating_system,
        "error_message": error_match.group(1).strip() if error_match else "",
        "attempted_steps": _attempted_steps(history + [{"sender": "user", "content": query}]),
        "recommended_steps": _recommended_steps(history),
        "diagnostic_results": [
            m.get("content", "") for index, m in enumerate(history)
            if m.get("sender") == "user" and index > 0
        ][-10:],
        "troubleshooting_stage": len([m for m in history if m.get("sender") == "assistant"]),
        "employee_feedback": query if any(term in query.lower() for term in ("didn't work", "still", "same error", "now it", "that worked", "fixed")) else "",
        "resolution_status": "resolved" if issue_intent == "resolution_confirmation" else "unconfirmed",
    }


def _offline_response(state: AgentState) -> str:
    query = state.get("query", "").strip()
    category = state.get("category", "General")
    history = state.get("history", [])
    lower = query.lower()
    employee_history = " ".join(m.get("content", "") for m in history if m.get("sender") == "user").lower()
    all_employee_text = f"{employee_history} {lower}"
    previous = " ".join(m.get("content", "").lower() for m in history if m.get("sender") == "assistant")
    acknowledgement = f"I understand {state.get('affected_application') or category.lower()} is giving you trouble."

    intent = state.get("issue_intent", "it_support")
    if intent == "greeting":
        return "Hello! Welcome to IT Support. How can I help you today? Are you experiencing a technical issue with your laptop, network, VPN, email, or an application?"
    if intent == "general_conversation":
        if "who are you" in lower or "what do you do" in lower or "what can you do" in lower:
            return "I'm your IT Support Assistant. I can help troubleshoot common work technology issues, guide you through safe checks, and help prepare a support ticket when IT staff need to investigate. What would you like help with?"
        return "I can help with IT and technical questions. Tell me which device, operating system, app, network, or account you have a question about."
    if intent == "out_of_scope":
        return "I’m here to help with IT support and technical troubleshooting, so I can’t assist with that request. If you have a computer, network, application, account, or security issue, tell me what’s happening and I’ll help."
    if intent == "unclear":
        return "I can help with IT-related technical issues. What device, application, account, or service isn’t working, and what do you see when you try?"
    if intent == "resolution_confirmation":
        return "Great, I'm glad it's working now. I'll mark this conversation as resolved. If the issue returns, you can start a new support conversation."
    if intent == "ticket_request":
        return "I can help you escalate this. Use **Review support ticket** below to check the issue details and conversation history, then submit it to IT. Add the business impact or urgency if it is time-sensitive."

    if category == "VPN":
        if "authentication failed" in all_employee_text and any(word in all_employee_text for word in ("portal", "credentials are correct", "password works")):
            guidance = "Since you can sign in to the company portal, the password itself is less likely to be the cause. Check whether the VPN sign-in is waiting for an MFA approval, then tell me whether you receive a prompt or an error after approving it. Do not share any MFA code."
        elif any(word in lower for word in ("authentication failed", "credentials", "password")):
            guidance = "Since the VPN reports an authentication problem, let's narrow down whether this is account sign-in or the VPN client. Can you sign in to your company’s normal web portal, and what exact VPN error appears (with any private details removed)?"
        elif "error" not in all_employee_text and "message" not in all_employee_text and not state.get("error_message"):
            guidance = "VPN failures can come from the local connection, sign-in, or the VPN gateway. What exact error message do you see, and does the VPN fail before or after you approve MFA?"
        else:
            guidance = "First confirm a normal website loads while the VPN is disconnected, then try one VPN reconnect. Tell me whether it fails before or after MFA and the exact error text; that will distinguish a local connection issue from sign-in or gateway trouble."
    elif category == "Network":
        if any(word in lower for word in ("wifi", "wi-fi")) and not any(word in all_employee_text for word in ("other device", "everyone", "coworker", "multiple")):
            guidance = "A Wi-Fi connection without internet can be caused by the access point, address assignment, or an upstream outage. Can another device on the same Wi-Fi open a website? This will tell us whether the issue is limited to your device."
        elif "dns" in lower:
            guidance = "A DNS issue can prevent names from resolving even when the network is reachable. Please tell me whether you can open a site by name and whether your organization’s internal sites fail too; don’t change DNS settings yet."
        else:
            guidance = "Let's check whether this affects just one service or the whole connection. Can you open one company internal site and one public website, and tell me which (if either) fails? Include the exact error if one appears."
    elif category == "Email / Outlook":
        if any(word in lower for word in ("not receiving", "no new email", "emails not", "not syncing")):
            guidance = "A delivery delay and an Outlook connection or sync issue need different checks. Can you see new messages in Outlook on the web, and does the desktop Outlook status show Connected or Disconnected?"
        elif any(word in lower for word in ("outbox", "stuck sending")):
            guidance = "An Outbox message can be stuck because of its attachment, connection, or send status. Is it one message or every message, and does Outlook show an error when you open it? Avoid deleting it for now."
        else:
            guidance = "What happens when you use Outlook: does it fail to open, show a specific error, or open but fail to send or receive? Please share the exact wording, with personal details removed."
    elif category == "Access & Permissions":
        if any(word in all_employee_text for word in ("login", "sign in", "password", "sso", "mfa")):
            guidance = "This may be an account sign-in or MFA issue. Can you sign in to another company service, and at what point does this fail (password entry, MFA, or after approval)? Share the exact error only; never send a password or MFA code."
        else:
            guidance = "This sounds like access to a particular resource rather than a general sign-in failure. Which folder, app, or page are you opening, and what exact permission message appears? Don't share confidential file contents."
    elif category == "Hardware & Printers":
        if "printer" in lower or "print" in lower:
            guidance = "Let's separate a printer connection issue from a queue or document issue. Is the printer showing as online, and does the problem affect every document or just one? Please include any printer error shown."
        else:
            guidance = "Let's narrow down the device issue before changing anything. Which device or component is affected, and what do you observe (for example, no power, no display, or an error light)?"
    elif category == "Software Installation":
        if any(word in lower for word in ("crash", "crashing", "freezes", "not opening", "won't open")):
            guidance = "An app crash may be tied to a recent change, a specific action, or the app itself. Which application is affected, when did it start, and do you see an error or crash code?"
        else:
            guidance = "Install failures can be caused by installer errors, licensing, or missing approval. Which app are you installing, where did you get the installer, and what exact error appears? Don’t bypass an admin or security prompt."
    elif category == "Operating System":
        guidance = "An OS startup or update problem can have several causes, so let's avoid recovery or reset actions until we know more. What screen or error do you see, and can you still sign in?"
    elif category == "Performance":
        guidance = "A slow computer can be caused by one busy app, limited resources, or a recent change. Does it slow down all the time or only with a particular app, and did it begin after an update or other change?"
    else:
        guidance = "I need one detail to choose the right troubleshooting path: which app, device, or service is affected, and what exactly happens when you try? Include any error text, but remove personal or confidential information."

    if history and any(term in lower for term in ("still", "didn't work", "did not work", "same error", "no", "not working")):
        if previous:
            acknowledgement = "Thanks for trying that. Since the issue is still happening, I’ll use what you’ve already checked and narrow down the next cause."
    return f"{acknowledgement}\n\n{guidance}\n\nTell me what you observe and I’ll choose the next check. If this is blocking critical work or affecting multiple people, let me know so we can prioritize escalation."


def generate_response_node(state: AgentState) -> Dict[str, Any]:
    query = state.get("query", "")
    category = state.get("category", "General")
    history = state.get("history", [])
    ai_model_used = settings.GROQ_MODEL
    urgency_context = f"{query} {_history_text(history)}".lower()
    high_impact = any(term in urgency_context for term in (
        "multiple users", "everyone", "whole team", "business critical", "production down",
        "can't work", "cannot work", "security incident", "lost laptop", "lost device",
    ))
    intent = state.get("issue_intent", "it_support")
    suggest_ticket = intent in ("it_support", "follow_up", "ticket_request", "unclear") and (
        high_impact or state.get("troubleshooting_stage", 0) >= 2 or intent == "ticket_request"
    )
    system_prompt = (
        "You are an intelligent AI IT Support Assistant for employees. Your scope is technical support for Windows, macOS, Linux, computers and laptops, operating systems, Wi-Fi and networks, software installation and errors, hardware, printers and peripherals, accounts and access, basic IT security, and technical troubleshooting. Answer only IT support and technical troubleshooting questions. Politely decline unrelated requests and redirect the employee to IT topics. Behave like an experienced, friendly, professional support engineer: patient, technically accurate, concise, and easy to understand.\n\n"
        "INTENT FIRST: Identify whether the latest message is a greeting, an IT/technical question, an IT support request, follow-up, troubleshooting feedback, clarification, error report, resolution confirmation, ticket request, unclear, or unrelated to IT. Do not treat every message as an incident. Greet briefly and redirect toward IT help. Answer general questions only when they are IT-related; politely decline unrelated requests and invite an IT support question. If an IT issue is unclear, ask one concise question about what is affected.\n\n"
        "TROUBLESHOOTING: Acknowledge the actual problem. Use all available history and structured state; retain the original issue and never make the employee repeat known details. Ask only for information needed next. Provide one diagnostic action, or at most two closely related actions, explain how to do them and the expected result, then ask what happened. Do not overwhelm with a checklist. If prior advice failed, acknowledge it and choose a different useful check. Never assume a recommended step was actually attempted; distinguish recommendations from employee-reported attempts and results.\n\n"
        "ACCURACY AND SAFETY: Explain likely causes as possibilities unless evidence confirms them. Never invent internal configuration, policies, or diagnostic results. Do not claim to have run a diagnostic unless an authorized tool actually ran; this workflow has no diagnostic tool results unless explicitly supplied. Never execute arbitrary LLM-generated commands. Never request passwords, OTP/MFA codes, recovery codes, API keys, or confidential credentials; never advise disabling security controls, bypassing policy, destructive resets, or unauthorized administrative actions. Warn before any step that could delete data, change security settings, or make a significant system change. Prefer safe, reversible checks. Avoid reinstalling or resetting as an initial step. Be transparent when details are insufficient. If administrator privileges are required, explain that clearly and recommend IT assistance. If operating system details are unknown and affect the instructions, ask which OS the employee uses before providing OS-specific steps.\n\n"
        "RESOLUTION AND ESCALATION: Do not claim an issue is fixed until the employee confirms it. If the employee clearly says it is working, acknowledge that and confirm resolution. Offer escalation for unresolved issues, privileged access, critical business impact, multiple affected employees, security concerns, or explicit employee requests. Explain why escalation is appropriate. The UI provides a reviewable ticket action; direct the employee to review the summary/history and submit it. Never create a ticket without the employee's confirmation and never mark an unresolved issue resolved.\n\n"
        "FORMAT: Keep replies conversational. For a troubleshooting step, briefly say what may be happening, give a clear numbered action, state the expected result, and ask for the outcome. Do not force headings into greetings or short answers. Use simple language and readable Markdown."
    )
    context = _history_text(history)
    user_prompt = (
        f"KNOWN CONTEXT (derived from the conversation; verify rather than assume):\n"
        f"Original problem: {state.get('original_problem') or query}\n"
        f"Category: {category}\n"
        f"Affected application/device if identified: {state.get('affected_application') or 'not identified'}\n"
        f"Operating system if identified: {state.get('operating_system') or 'not identified'}\n"
        f"Error text if identified: {state.get('error_message') or 'not identified'}\n"
        f"Employee-reported steps actually attempted: {state.get('attempted_steps') or 'none confirmed'}\n"
        f"Steps the assistant recommended (not necessarily attempted): {state.get('recommended_steps') or 'none recorded'}\n"
        f"Employee observations and diagnostic results: {state.get('diagnostic_results') or 'none recorded'}\n"
        f"Current intent: {state.get('issue_intent', 'it_support')}\n"
        f"Resolution status: {state.get('resolution_status', 'unconfirmed')}\n"
        f"Current troubleshooting stage: {state.get('troubleshooting_stage', 0)}\n"
        + (f"VERIFIED COMPANY KNOWLEDGE BASE (prioritize these proven fixes if relevant):\n{state.get('kb_context')}\n\n" if state.get("kb_context") else "")
        + f"Full conversation so far:\n{context or '(new conversation)'}\n\n"
        f"Latest employee message:\n{query}\n\n"
        "Respond to the latest message according to its intent. Write only the next helpful conversational response. Do not repeat a confirmed attempted step."
    )

    if settings.GROQ_API_KEY and not settings.GROQ_API_KEY.startswith("mock-"):
        try:
            from openai import OpenAI

            client = OpenAI(api_key=settings.GROQ_API_KEY, base_url=settings.GROQ_BASE_URL)
            completion = client.chat.completions.create(
                model=settings.GROQ_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.25,
                max_tokens=700,
            )
            response_content = completion.choices[0].message.content
            if response_content and response_content.strip():
                return {
                    "response_content": response_content.strip(),
                    "troubleshooting_steps": response_content.strip(),
                    "suggest_ticket": suggest_ticket,
                    "ai_model": ai_model_used,
                }
        except Exception as exc:
            logger.warning("Groq completion call failed (%s). Using contextual offline triage.", exc)

    response_content = _offline_response(state)
    return {
        "response_content": response_content,
        "troubleshooting_steps": response_content,
        "suggest_ticket": suggest_ticket,
        "ai_model": "fallback",
    }


def _retrieve_kb_context(
    db: Session,
    query: str,
    original_problem: str,
    category: str,
    limit: int = 3,
) -> str:
    """Keyword + category retrieval from KnowledgeBaseEntry (Option 1: no embeddings)."""
    entries = db.query(KnowledgeBaseEntry).all()
    if not entries:
        return ""

    search_text = f"{original_problem} {query}".lower()
    stop_words = {
        "the", "and", "for", "with", "that", "this", "from", "have", "has", "not",
        "but", "are", "was", "were", "can", "cant", "cannot", "how", "what", "when",
        "why", "my", "our", "your", "still", "working", "issue", "problem", "error",
    }
    keywords = {w for w in re.findall(r"[a-z0-9]{3,}", search_text) if w not in stop_words}

    scored = []
    for entry in entries:
        if not (entry.admin_solution or entry.bot_solution):
            continue
        score = 0
        if category and entry.category.lower() == category.lower():
            score += 3
        entry_words = set(re.findall(r"[a-z0-9]{3,}", entry.problem.lower()))
        overlap = len(keywords & entry_words)
        score += overlap * 2
        if entry.admin_solution:
            score += 1  # Prefer admin-verified solutions on ties
        if score > 0 and (overlap > 0 or (category != "General" and entry.category.lower() == category.lower())):
            scored.append((score, entry))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    top_entries = [entry for _, entry in scored[:limit]]
    if not top_entries:
        return ""

    blocks = []
    for idx, entry in enumerate(top_entries, start=1):
        parts = [f"[KB #{idx}] Category: {entry.category}", f"Problem: {entry.problem}"]
        if entry.admin_solution:
            parts.append(f"Admin Solution: {entry.admin_solution}")
        if entry.bot_solution:
            parts.append(f"Chatbot Solution: {entry.bot_solution}")
        blocks.append("\n".join(parts))
    return "\n---\n".join(blocks)


def retrieve_kb_node(state: AgentState, db: Session) -> Dict[str, Any]:
    kb_context = _retrieve_kb_context(
        db=db,
        query=state.get("query", ""),
        original_problem=state.get("original_problem", ""),
        category=state.get("category", "General"),
    )
    return {"kb_context": kb_context}


def save_conversation_node(state: AgentState, db: Session) -> Dict[str, Any]:
    """Saves assistant Message for full employee chat history, updates summary, and updates KB if resolved."""
    conversation_id = state.get("conversation_id")
    response_content = state.get("response_content", "").strip()
    problem_summary = (state.get("original_problem") or state.get("query", "")).strip()
    category = state.get("category", "General")

    assistant_msg = Message(
        conversation_id=conversation_id,
        sender="assistant",
        content=response_content,
        troubleshooting_steps=state.get("troubleshooting_steps", ""),
        category=category,
        ai_model=state.get("ai_model", "fallback"),
        suggest_ticket=state.get("suggest_ticket", False),
    )
    db.add(assistant_msg)

    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if conv:
        if conv.title == "New IT Support Chat" and state.get("query"):
            conv.title = state["query"][:50].strip()
        conv.category = category
        if problem_summary:
            conv.problem_summary = problem_summary
        if response_content:
            conv.solution_summary = response_content
        conv.updated_at = datetime.datetime.utcnow()

        if state.get("resolution_status") == "resolved":
            conv.is_resolved = True
            conv.status = ConversationStatus.RESOLVED.value
            conv.resolved_at = datetime.datetime.utcnow()

            existing_kb = (
                db.query(KnowledgeBaseEntry)
                .filter(KnowledgeBaseEntry.conversation_id == conv.id)
                .first()
            )
            if not existing_kb and (conv.problem_summary or conv.title) and conv.solution_summary:
                db.add(
                    KnowledgeBaseEntry(
                        problem=conv.problem_summary or conv.title,
                        category=conv.category or "General",
                        bot_solution=conv.solution_summary,
                        source="chat_resolved",
                        conversation_id=conv.id,
                    )
                )

    db.commit()
    db.refresh(assistant_msg)
    return {"saved_message_id": assistant_msg.id}


def input_guardrail_node(state: AgentState) -> Dict[str, Any]:
    """Runs Input Validation -> Security Validation -> IT Scope Validation."""
    res = validate_input(state.get("query", ""), history=state.get("history", []))
    if not res.allowed:
        return {
            "input_blocked": True,
            "guardrail_action": res.action,
            "guardrail_reason": res.reason or "Blocked by input guardrail",
            "response_content": res.user_message or "",
            "troubleshooting_steps": res.user_message or "",
            "suggest_ticket": False,
            "ai_model": "guardrail",
        }
    return {
        "query": res.sanitized_text,
        "input_blocked": False,
        "guardrail_action": "allow",
        "guardrail_reason": None,
    }


def output_guardrail_node(state: AgentState) -> Dict[str, Any]:
    """Runs Risk Analysis -> Output Validation on AI-generated response."""
    res = validate_output(state.get("response_content", ""))
    risk_level = res.risk_analysis.risk_level.value if res.risk_analysis else RiskLevel.LOW.value
    suggest_ticket = state.get("suggest_ticket", False)
    if res.action == "replace" and risk_level == RiskLevel.CRITICAL.value:
        suggest_ticket = True
    return {
        "response_content": res.final_response,
        "troubleshooting_steps": res.final_response,
        "output_risk_level": risk_level,
        "suggest_ticket": suggest_ticket,
    }


def _route_after_input_guardrail(state: AgentState) -> str:
    return "save_conversation" if state.get("input_blocked") else "process_query"


def build_it_support_graph(db: Session):
    workflow = StateGraph(AgentState)
    workflow.add_node("input_guardrail", input_guardrail_node)
    workflow.add_node("process_query", process_query_node)
    workflow.add_node("retrieve_kb", lambda state: retrieve_kb_node(state, db=db))
    workflow.add_node("generate_response", generate_response_node)
    workflow.add_node("output_guardrail", output_guardrail_node)
    workflow.add_node("save_conversation", lambda state: save_conversation_node(state, db=db))

    workflow.set_entry_point("input_guardrail")
    workflow.add_conditional_edges(
        "input_guardrail",
        _route_after_input_guardrail,
        {
            "save_conversation": "save_conversation",
            "process_query": "process_query",
        },
    )
    workflow.add_edge("process_query", "retrieve_kb")
    workflow.add_edge("retrieve_kb", "generate_response")
    workflow.add_edge("generate_response", "output_guardrail")
    workflow.add_edge("output_guardrail", "save_conversation")
    workflow.add_edge("save_conversation", END)
    return workflow.compile()


def run_support_workflow(
    db: Session,
    user_id: int,
    conversation_id: int,
    query: str,
    history: list = None,
) -> Dict[str, Any]:
    graph = build_it_support_graph(db)
    initial_state: AgentState = {
        "query": query,
        "conversation_id": conversation_id,
        "user_id": user_id,
        "history": history or [],
        "response_content": "",
        "troubleshooting_steps": None,
        "suggest_ticket": False,
        "ai_model": None,
        "resolution_status": "unconfirmed",
    }
    return graph.invoke(initial_state)
