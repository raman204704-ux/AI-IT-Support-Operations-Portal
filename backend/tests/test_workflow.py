from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.config import settings
from app.database import SessionLocal
from app.models import User, Conversation
from app.workflow.graph import process_query_node, generate_response_node, run_support_workflow


def test_query_category_classification():
    assert process_query_node({"query": "Wi-Fi is connected but DNS fails"})["category"] == "Network"
    assert process_query_node({"query": "GlobalProtect VPN cannot connect"})["category"] == "VPN"
    assert process_query_node({"query": "Outlook OST not syncing"})["category"] == "Email / Outlook"
    assert process_query_node({"query": "My password is locked"})["category"] == "Access & Permissions"
    assert process_query_node({"query": "Floor 2 printer spooler stuck"})["category"] == "Hardware & Printers"
    assert process_query_node({"query": "Need to install Slack"})["category"] == "Software Installation"


def test_message_intent_and_recommended_vs_attempted_steps():
    assert process_query_node({"query": "Hi!"})["issue_intent"] == "greeting"
    assert process_query_node({"query": "How are you?"})["issue_intent"] == "general_conversation"
    assert process_query_node({"query": "It's working now."})["resolution_status"] == "resolved"
    assert process_query_node({"query": "Please create a ticket"})["issue_intent"] == "ticket_request"

    state = process_query_node({
        "query": "I tried that, but the VPN still fails.",
        "history": [
            {"sender": "user", "content": "GlobalProtect VPN won't connect"},
            {"sender": "assistant", "content": "1. Check whether the regular internet connection works."},
        ],
    })
    assert state["recommended_steps"] == ["Check whether the regular internet connection works."]
    assert state["attempted_steps"] == ["I tried that, but the VPN still fails."]


def test_contextual_offline_triage_for_ten_it_scenarios(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "mock-no-key")
    scenarios = [
        ("VPN", "GlobalProtect VPN fails with authentication failed"),
        ("Network", "My laptop connects to Wi-Fi but cannot open websites"),
        ("Email / Outlook", "Outlook is not receiving new emails"),
        ("Access & Permissions", "Login failure: SSO says access denied"),
        ("Software Installation", "The Slack installer fails with error 1603"),
        ("Hardware & Printers", "The printer is online but print jobs stay queued"),
        ("Software Installation", "Teams crashes when I join a meeting"),
        ("Access & Permissions", "I get a permission error opening the finance folder"),
        ("Performance", "My laptop is slow all the time"),
        ("Network", "The office network is down for everyone"),
    ]

    responses = []
    for expected_category, query in scenarios:
        state = process_query_node({"query": query, "history": []})
        assert state["category"] == expected_category
        result = generate_response_node({"query": query, "history": [], **state})
        assert len(result["response_content"]) > 50
        assert "restart the affected application" not in result["response_content"].lower()
        responses.append(result["response_content"])

    assert len(set(responses)) == len(scenarios)


def test_follow_up_uses_previous_context_and_attempts(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "mock-no-key")
    history = [
        {"sender": "user", "content": "GlobalProtect VPN will not connect"},
        {"sender": "assistant", "content": "1. Confirm the internet works before connecting. What error appears?"},
        {"sender": "user", "content": "It says authentication failed. My password works in the company portal."},
    ]
    state = process_query_node({"query": "Still fails after that", "history": history})
    result = generate_response_node({"query": "Still fails after that", "history": history, **state})
    assert state["category"] == "VPN"
    assert "confirm the internet works" in " ".join(state["recommended_steps"]).lower()
    assert state["attempted_steps"] == []
    assert "Since your credentials appear correct" in result["response_content"]


def test_groq_llm_invocation_when_key_present(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_test_key_123")
    monkeypatch.setattr(settings, "GROQ_MODEL", "llama-3.1-8b-instant")
    monkeypatch.setattr(settings, "GROQ_BASE_URL", "https://api.groq.com/openai/v1")

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="1. Run ipconfig /flushdns\n2. Reconnect Wi-Fi"))]
    )

    with patch("openai.OpenAI", return_value=mock_client) as openai_cls:
        result = generate_response_node(
            {
                "query": "My Wi-Fi has no internet",
                "category": "Network",
                "history": [{"sender": "user", "content": "Hello"}],
            }
        )

    openai_cls.assert_called_once_with(
        api_key="gsk_test_key_123",
        base_url="https://api.groq.com/openai/v1",
    )
    mock_client.chat.completions.create.assert_called_once()
    call_kwargs = mock_client.chat.completions.create.call_args.kwargs
    assert call_kwargs["model"] == "llama-3.1-8b-instant"
    assert "ipconfig /flushdns" in result["response_content"]
    assert result["suggest_ticket"] is False


def test_langgraph_workflow_execution():
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.role == "employee").first()
        assert user is not None

        conv = Conversation(user_id=user.id, title="Test Wi-Fi Issue", status="active")
        db.add(conv)
        db.commit()
        db.refresh(conv)

        final_state = run_support_workflow(
            db=db,
            user_id=user.id,
            conversation_id=conv.id,
            query="My laptop is connected to Wi-Fi, but the internet is not working.",
        )

        assert final_state is not None
        assert "response_content" in final_state
        assert len(final_state["response_content"]) > 20
        assert final_state.get("suggest_ticket") is True
        assert final_state.get("saved_message_id") is not None
    finally:
        db.close()
