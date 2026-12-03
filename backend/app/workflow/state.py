from typing import TypedDict, List, Dict, Optional


class AgentState(TypedDict, total=False):
    query: str
    conversation_id: int
    user_id: int
    history: List[Dict[str, str]]
    category: str
    issue_intent: str
    original_problem: str
    affected_application: str
    operating_system: str
    error_message: str
    attempted_steps: List[str]
    recommended_steps: List[str]
    employee_feedback: str
    diagnostic_results: List[str]
    troubleshooting_stage: int
    resolution_status: str
    kb_context: str
    input_blocked: bool
    guardrail_action: str
    guardrail_reason: Optional[str]
    output_risk_level: str
    response_content: str
    troubleshooting_steps: Optional[str]
    suggest_ticket: bool
    saved_message_id: Optional[int]
