"""Human-in-the-loop email: draft is read aloud, send happens ONLY after "yes"."""
from __future__ import annotations

import pytest

from app.ai.orchestrator import execute_command, resolve_pending_confirmation
from app.google import drafting
from app.security.confirmation import get_confirmation_store, reset_confirmation_store


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from app.voice import echo_guard
    echo_guard._RECENT_REPLIES.clear()
    from app.voice.speaker_verify import SpeakerGate
    monkeypatch.setattr(SpeakerGate, "is_enabled", staticmethod(lambda: False))
    reset_confirmation_store()
    from app.ai import gemini_agent
    gemini_agent.clear_history()
    sent: list[tuple] = []
    monkeypatch.setattr(drafting, "send_approved", lambda to, s, b: sent.append((to, s, b)) or "sent")
    monkeypatch.setattr(drafting, "draft_email", lambda to, topic: ("Leave request", "Hi, I need leave.\nRegards, Manjot"))
    yield sent
    reset_confirmation_store()
    gemini_agent.clear_history()


def test_draft_reads_aloud_and_sends_nothing_yet(_clean):
    r = execute_command("email draft kar boss@x.com about leave number 1", speak=False)
    assert r.ok and "Leave request" in r.response and "Hi, I need leave" in r.response
    assert "ਹਾਂ" in r.response and "yes" not in r.response.lower()  # clean Gurmukhi for TTS
    assert _clean == []  # nothing sent before approval
    assert get_confirmation_store().get() is not None


def test_yes_sends_exactly_once(_clean):
    execute_command("email draft kar boss@x.com about leave number 2", speak=False)
    r = resolve_pending_confirmation(True)
    assert r.ok
    assert _clean == [("boss@x.com", "Leave request", "Hi, I need leave.\nRegards, Manjot")]
    assert resolve_pending_confirmation(True).response.startswith("There's nothing")
    assert len(_clean) == 1


def test_no_cancels_and_never_sends(_clean):
    execute_command("email draft kar boss@x.com about leave number 3", speak=False)
    r = resolve_pending_confirmation(False)
    assert r.ok and "ਰੱਦ" in r.response
    assert _clean == [] and get_confirmation_store().get() is None


def test_draft_failure_creates_no_pending(monkeypatch, _clean):
    monkeypatch.setattr(drafting, "draft_email", lambda to, topic: None)
    r = execute_command("email draft kar boss@x.com about leave number 4", speak=False)
    assert "ਨਹੀਂ" in r.response
    assert get_confirmation_store().get() is None and _clean == []


def test_parse_draft():
    assert drafting.parse_draft("SUBJECT: Hi\nBODY: Body text", "t") == ("Hi", "Body text")
    assert drafting.parse_draft("just text", "topic") == ("topic", "just text")


# ---- dashboard Pending Email card (read-only endpoint) ----

def _client():
    from fastapi.testclient import TestClient
    from app.core.config import settings
    from app.dashboard.server import app
    return TestClient(app), {"Authorization": f"Bearer {settings.dashboard_token}"}


def test_pending_endpoint_requires_token():
    client, _ = _client()
    assert client.get("/api/confirmation/pending").status_code == 401


def test_pending_endpoint_shows_draft_then_clears_after_no(_clean):
    client, auth = _client()
    assert client.get("/api/confirmation/pending", headers=auth).json() == {"pending": False}
    execute_command("email draft kar boss@x.com about leave number 5", speak=False)
    body = client.get("/api/confirmation/pending", headers=auth).json()
    assert body["pending"] is True and body["id"]
    assert body["email"] == {"to": "boss@x.com", "subject": "Leave request", "body": "Hi, I need leave.\nRegards, Manjot"}
    assert 0 < body["expires_in"] <= 120
    assert _clean == []  # viewing the card never sends
    resolve_pending_confirmation(False)
    assert client.get("/api/confirmation/pending", headers=auth).json() == {"pending": False}


def test_cyber_glass_page_served():
    client, _ = _client()
    r = client.get("/")
    assert r.status_code == 200 and client.get("/cyber").status_code == 200 and 'id="reactorOrb"' in r.text


# ---- voice send flow: a pending draft wins over every other route ----

import types as pytypes  # noqa: E402

from app.ai import gemini_agent as ga  # noqa: E402
from app.ai.conversation import ConversationIntent, classify_intent  # noqa: E402
from app.ai.orchestrator import pending_email_intent  # noqa: E402


class _SpyContext:
    """Duck-typed CommandContext: records any laptop action (open_url, browser...)."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, a)) or "done"


@pytest.fixture
def routes(monkeypatch):
    agent_calls = []
    monkeypatch.setattr(ga, "run_agent", lambda *a, **k: agent_calls.append(a))
    monkeypatch.setitem(ga.TOOL_FUNCS, "browser_control", lambda **k: agent_calls.append(("browser", k)))
    return pytypes.SimpleNamespace(ctx=_SpyContext(), agent=agent_calls)


def _draft(ctx):
    execute_command("email draft kar boss@x.com about leave number 9", context=ctx, speak=False)
    assert get_confirmation_store().get() is not None
    calls = getattr(ctx, "calls", None)
    if calls is not None:
        calls.clear()


SEND_PHRASES = [
    "yes", "Cyber, yes send karo", "guess send karo", "guess", "jess", "bhej do", "send karo",
    "email send karo", "email te oho mail send karo", "oho mail send karo", "hanji bhej do",
    "Main wait karda paya wa email send karo", "ਹਾਂ ਜੀ ਭੇਜ ਦਿਓ", "ਭੇਜ ਦਿਓ",
]


@pytest.mark.parametrize("phrase", SEND_PHRASES)
def test_any_send_phrase_sends_pending_draft(phrase, _clean, routes):
    _draft(routes.ctx)
    routes.agent.clear()
    assert classify_intent(phrase) is ConversationIntent.COMMAND  # voice path reaches execute_command
    r = execute_command(phrase, context=routes.ctx, speak=False)
    assert r.ok and r.command_name == "email_send_draft"
    assert _clean == [("boss@x.com", "Leave request", "Hi, I need leave.\nRegards, Manjot")]
    assert routes.ctx.calls == [] and routes.agent == []  # never guess.com / mail.google.com / Gemini
    assert get_confirmation_store().get() is None


@pytest.mark.parametrize("phrase", ["no", "nahi bhejna", "cancel kar do", "ਨਹੀਂ", "send mat karo"])
def test_negative_phrase_cancels_pending_draft(phrase, _clean, routes):
    _draft(routes.ctx)
    r = execute_command(phrase, context=routes.ctx, speak=False)
    assert r.ok and "ਰੱਦ" in r.response
    assert _clean == [] and get_confirmation_store().get() is None


@pytest.mark.parametrize("phrase", [
    "youtube kholo", "whatsapp message send karo", "subject badal do", "new@b.com nu email send karo",
])
def test_unrelated_or_edit_phrases_are_not_intercepted(phrase, _clean, routes):
    _draft(routes.ctx)
    assert pending_email_intent(phrase) is None


def test_no_pending_draft_means_no_interception(_clean):
    assert pending_email_intent("guess send karo") is None
    assert pending_email_intent("yes") is None


def test_cyber_feature_send_email_uses_pending_draft(_clean, routes):
    _draft(routes.ctx)
    res = ga.cyber_feature("send email")
    assert res["ok"] and len(_clean) == 1 and routes.ctx.calls == []


def test_cyber_feature_send_email_without_draft_asks_in_gurmukhi(_clean):
    res = ga.cyber_feature("send email")
    assert res["ok"] and "ਕਿਸ ਨੂੰ" in res["message"] and _clean == []


def test_send_pending_email_tool(_clean, routes):
    assert not ga.execute_tool("send_pending_email", {})["ok"]  # nothing pending
    _draft(routes.ctx)
    res = ga.execute_tool("send_pending_email", {})
    assert res["ok"] and res["final"] and len(_clean) == 1


# ---- multi-turn drafting through the Gemini agent (fake client) ----

def _text_of(contents) -> str:
    return " ".join(getattr(p, "text", None) or "" for c in contents for p in (c.parts or []))


class _ScriptedModels:
    def __init__(self, steps):
        self.steps = list(steps)
        self.seen = []

    def generate_content(self, model, contents, config):
        self.seen.append(_text_of(contents))
        calls, text = self.steps.pop(0)
        from google.genai import types as gt
        parts = [gt.Part.from_function_call(name=n, args=a) for n, a in calls] or [gt.Part.from_text(text=text)]
        return pytypes.SimpleNamespace(
            function_calls=[pytypes.SimpleNamespace(name=n, args=a) for n, a in calls] or None, text=text,
            candidates=[pytypes.SimpleNamespace(content=gt.Content(role="model", parts=parts))])


def _agent(models, transcript):
    return ga.run_agent(transcript, client=pytypes.SimpleNamespace(models=models), models=["m"])


def test_multi_turn_recipient_then_body_then_confirm(monkeypatch, _clean):
    monkeypatch.setattr(drafting, "draft_email", lambda to, topic: pytest.fail("dictated body must be verbatim"))
    addr = "cybersinghai0506@gmail.com"
    models = _ScriptedModels([
        ([], "ਠੀਕ ਹੈ, ਈਮੇਲ ਵਿੱਚ ਕੀ ਲਿਖਣਾ ਹੈ?"),
        ([("draft_email", {"to": addr, "body": "Hi Manjot Singh"})], ""),
    ])
    first = _agent(models, f"{addr} te")
    assert first.ok and get_confirmation_store().get() is None
    second = _agent(models, "Is email te likhna wa, Hi Manjot Singh, bus")
    assert addr in models.seen[1]  # turn 1 (the recipient) reached Gemini as history
    assert second.needs_confirmation and "ਹਾਂ" in second.text and "yes" not in second.text.lower()
    pending = get_confirmation_store().get()
    assert drafting.get_draft_preview(pending.id)["body"] == "Hi Manjot Singh"
    assert _clean == []
    r = execute_command("guess send karo", speak=False)
    assert r.ok and _clean == [(addr, "Hi Manjot Singh", "Hi Manjot Singh")]


def test_agent_sees_pending_draft_and_sends_with_tool(_clean):
    _draft(_SpyContext())
    models = _ScriptedModels([([("send_pending_email", {})], "")])
    reply = _agent(models, "theek aa hun chala do")
    assert "Leave request" in models.seen[0] and "send_pending_email" in models.seen[0]
    assert reply.ok and len(_clean) == 1


def test_agent_plain_text_send_claim_is_blocked(_clean):
    models = _ScriptedModels([([], "ਮੈਂ ਉਹੀ ਈਮੇਲ ਭੇਜ ਰਹੀ ਹਾਂ")])
    reply = _agent(models, "oh wali email bhej")
    assert reply.text == ga._ASK_EMAIL_MSG and _clean == []


# ---- "new mail type karo": draft flow, never a blocked Gmail click --------------------------

@pytest.mark.parametrize("phrase", ["new mail type karo", "Cyber new mail type karo", "mail likho",
                                    "compose mail", "ਨਵੀਂ ਮੇਲ ਲਿਖੋ"])
def test_new_mail_without_recipient_asks_for_address(phrase, monkeypatch, _clean):
    from app.ai import gemini_agent as ga, orchestrator
    orchestrator.clear_email_memory()
    agent_calls: list = []
    monkeypatch.setattr(ga, "run_agent", lambda *a, **k: agent_calls.append(a))
    r = execute_command(phrase, speak=False)
    assert r.ok and r.command_name == "email_ask_recipient"
    assert "ਈਮੇਲ ਐਡਰੈੱਸ" in r.response and r.response.count("?") <= 1
    assert agent_calls == [] and _clean == [] and get_confirmation_store().get() is None
    orchestrator.clear_email_memory()


@pytest.mark.parametrize("phrase", ["gmail kholo", "whatsapp message type karo"])
def test_open_gmail_and_other_channels_are_not_hijacked(phrase):
    from app.ai import orchestrator
    orchestrator.clear_email_memory()
    assert orchestrator._email_compose_plan(phrase) is None


def test_failed_agent_mail_action_gives_short_gurmukhi_not_raw_error(monkeypatch, _clean):
    from app.ai import gemini_agent as ga, orchestrator
    orchestrator.clear_email_memory()
    raw = "Action blocked: could not click the Compose button in Chrome (automation refused)."
    monkeypatch.setattr(ga, "run_agent", lambda *a, **k: ga.AgentReply(ok=False, text=raw, tool_calls=[]))
    r = execute_command("gmail kholo", speak=False)
    assert r.ok and r.command_name == "email_ask_recipient"
    assert r.response == orchestrator.EMAIL_AGENT_FAILED_REPLY and "blocked" not in r.response.lower()
