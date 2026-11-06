"""
Phase 12 tests: real enforcement of the permission model
(app/security/confirmation.py, app/ai/orchestrator.py's gate) and the
confirm_yes/confirm_no voice commands.

Since NOTHING in the real COMMAND_REGISTRY is CONFIRM_REQUIRED/HIGH_RISK
(every phase from 7-11 deliberately left destructive actions declared
but unwired), the gate itself is exercised here through SYNTHETIC
commands built with the exact same Command/CommandContext shape as the
real registry, passed to execute_command() via its existing `registry=`
parameter -- the same seam every earlier phase's tests already used.
This proves the mechanism works without wiring any real destructive
action to voice as a side effect of testing it.

Uses a throwaway SQLite database (tmp_path) for audit_log writes.

Run with:
    pytest -q
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY, Command, CommandError  # noqa: E402
from app.ai.orchestrator import execute_command, find_command, resolve_pending_confirmation  # noqa: E402
import app.core.database as database_mod  # noqa: E402
import app.security.confirmation as confirmation_mod  # noqa: E402
from app.security.confirmation import (  # noqa: E402
    ConfirmationStore,
    PendingConfirmation,
    get_confirmation_store,
    reset_confirmation_store,
)
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


@pytest.fixture
def audit_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture(autouse=True)
def _clean_confirmation_state():
    """Every test starts and ends with no pending confirmation, so
    tests can never leak state into each other."""
    reset_confirmation_store()
    yield
    reset_confirmation_store()


def _audit_rows(order="id"):
    with database_mod.get_connection() as conn:
        rows = conn.execute(
            f"SELECT tool_name, permission_level, confirmed, result, detail FROM audit_log ORDER BY {order}"
        ).fetchall()
    return [dict(r) for r in rows]


def _make_command(name, permission, pattern=r"\bdo the thing\b", calls=None):
    calls = calls if calls is not None else []

    def handler(match, ctx):
        calls.append(name)
        return f"{name} executed."

    return Command(
        name=name, permission=permission, pattern=re.compile(pattern),
        handle=handler, description=f"do {name}",
    ), calls


# =====================================================================
# app/security/confirmation.py -- PendingConfirmation / ConfirmationStore
# =====================================================================

def test_pending_confirmation_is_not_expired_when_fresh():
    cmd, _ = _make_command("x", PermissionLevel.CONFIRM_REQUIRED)
    pending = PendingConfirmation(command=cmd, match=None, context=None, transcript="do the thing")
    assert not pending.is_expired()


def test_pending_confirmation_expires_after_the_ttl(monkeypatch):
    monkeypatch.setattr(confirmation_mod, "PENDING_CONFIRMATION_TTL_SECONDS", 0.05)
    cmd, _ = _make_command("x", PermissionLevel.CONFIRM_REQUIRED)
    pending = PendingConfirmation(command=cmd, match=None, context=None, transcript="do the thing")
    time.sleep(0.1)
    assert pending.is_expired()


def test_store_get_returns_none_when_nothing_pending():
    store = ConfirmationStore()
    assert store.get() is None


def test_store_set_then_get_returns_it():
    store = ConfirmationStore()
    cmd, _ = _make_command("x", PermissionLevel.CONFIRM_REQUIRED)
    pending = PendingConfirmation(command=cmd, match=None, context=None, transcript="t")
    store.set(pending)
    assert store.get() is pending


def test_store_set_returns_the_previous_pending_item():
    store = ConfirmationStore()
    cmd1, _ = _make_command("a", PermissionLevel.CONFIRM_REQUIRED)
    cmd2, _ = _make_command("b", PermissionLevel.CONFIRM_REQUIRED)
    first = PendingConfirmation(command=cmd1, match=None, context=None, transcript="t1")
    second = PendingConfirmation(command=cmd2, match=None, context=None, transcript="t2")
    store.set(first)
    previous = store.set(second)
    assert previous is first
    assert store.get() is second


def test_store_clear_removes_the_pending_item():
    store = ConfirmationStore()
    cmd, _ = _make_command("x", PermissionLevel.CONFIRM_REQUIRED)
    store.set(PendingConfirmation(command=cmd, match=None, context=None, transcript="t"))
    store.clear()
    assert store.get() is None


def test_store_get_auto_clears_an_expired_item(monkeypatch):
    monkeypatch.setattr(confirmation_mod, "PENDING_CONFIRMATION_TTL_SECONDS", 0.05)
    store = ConfirmationStore()
    cmd, _ = _make_command("x", PermissionLevel.CONFIRM_REQUIRED)
    store.set(PendingConfirmation(command=cmd, match=None, context=None, transcript="t"))
    time.sleep(0.1)
    assert store.get() is None


def test_get_confirmation_store_is_a_process_wide_singleton():
    assert get_confirmation_store() is get_confirmation_store()


# =====================================================================
# app/security/confirmation.py -- audit logging
# =====================================================================

def test_audit_log_entry_writes_a_real_row(audit_db):
    from app.security.confirmation import audit_log_entry

    audit_log_entry("some_tool", PermissionLevel.HIGH_RISK, confirmed=True, result="success", detail="did it")
    rows = _audit_rows()
    assert len(rows) == 1
    assert rows[0]["tool_name"] == "some_tool"
    assert rows[0]["permission_level"] == int(PermissionLevel.HIGH_RISK)
    assert rows[0]["confirmed"] == 1
    assert rows[0]["result"] == "success"


def test_audit_log_entry_confirmed_false_is_stored_as_zero(audit_db):
    from app.security.confirmation import audit_log_entry

    audit_log_entry("t", PermissionLevel.CONFIRM_REQUIRED, confirmed=False, result="pending")
    assert _audit_rows()[0]["confirmed"] == 0


# =====================================================================
# The gate itself: SAFE/LOW_RISK unaffected, CONFIRM_REQUIRED/HIGH_RISK
# never silently execute
# =====================================================================

@pytest.mark.parametrize("permission", [PermissionLevel.SAFE, PermissionLevel.LOW_RISK])
def test_safe_and_low_risk_commands_execute_immediately(audit_db, permission):
    cmd, calls = _make_command("ok_action", permission)
    result = execute_command("do the thing", registry=[cmd])
    assert result.ok
    assert calls == ["ok_action"]
    assert result.response == "ok_action executed."


@pytest.mark.parametrize("permission", [PermissionLevel.CONFIRM_REQUIRED, PermissionLevel.HIGH_RISK])
def test_confirm_required_and_high_risk_never_execute_on_first_ask(audit_db, permission):
    cmd, calls = _make_command("risky_action", permission)
    result = execute_command("do the thing", registry=[cmd])
    assert result.ok  # the PROMPT succeeded; the underlying action did not run
    assert calls == [], "the handler must not run before confirmation"
    assert "requires confirmation" in result.response
    assert "yes" in result.response.lower()


def test_high_risk_prompt_mentions_high_risk_explicitly(audit_db):
    cmd, _ = _make_command("dangerous", PermissionLevel.HIGH_RISK)
    result = execute_command("do the thing", registry=[cmd])
    assert "high-risk" in result.response.lower()


def test_confirm_required_prompt_does_not_claim_high_risk(audit_db):
    cmd, _ = _make_command("moderate", PermissionLevel.CONFIRM_REQUIRED)
    result = execute_command("do the thing", registry=[cmd])
    assert "high-risk" not in result.response.lower()


def test_asking_for_a_gated_action_writes_a_pending_audit_row(audit_db):
    cmd, _ = _make_command("risky_action", PermissionLevel.HIGH_RISK)
    execute_command("do the thing", registry=[cmd])
    rows = _audit_rows()
    assert len(rows) == 1
    assert rows[0]["result"] == "pending"
    assert rows[0]["confirmed"] == 0


def test_an_unrelated_transcript_never_runs_the_pending_action(audit_db):
    cmd, calls = _make_command("risky_action", PermissionLevel.HIGH_RISK)
    execute_command("do the thing", registry=[cmd])
    execute_command("what's the time", registry=[cmd])  # doesn't match cmd's pattern -> unmatched
    assert calls == []


# =====================================================================
# Resolving a pending confirmation: yes / no / nothing pending
# =====================================================================

def test_resolve_confirmed_true_runs_the_gated_handler(audit_db):
    cmd, calls = _make_command("risky_action", PermissionLevel.HIGH_RISK)
    execute_command("do the thing", registry=[cmd])
    result = resolve_pending_confirmation(confirmed=True)
    assert result.ok
    assert calls == ["risky_action"]
    assert result.response == "risky_action executed."


def test_resolve_confirmed_false_never_runs_the_handler(audit_db):
    cmd, calls = _make_command("risky_action", PermissionLevel.HIGH_RISK)
    execute_command("do the thing", registry=[cmd])
    result = resolve_pending_confirmation(confirmed=False)
    assert result.ok
    assert calls == []
    assert "cancelled" in result.response.lower()


def test_resolve_with_nothing_pending_is_a_harmless_no_op(audit_db):
    result = resolve_pending_confirmation(confirmed=True)
    assert result.ok
    assert "nothing waiting" in result.response.lower()


def test_confirming_clears_the_pending_state():
    cmd, _ = _make_command("risky_action", PermissionLevel.HIGH_RISK)
    execute_command("do the thing", registry=[cmd])
    resolve_pending_confirmation(confirmed=True)
    assert get_confirmation_store().get() is None


def test_a_second_confirm_after_resolution_does_not_re_execute(audit_db):
    cmd, calls = _make_command("risky_action", PermissionLevel.HIGH_RISK)
    execute_command("do the thing", registry=[cmd])
    resolve_pending_confirmation(confirmed=True)
    resolve_pending_confirmation(confirmed=True)  # nothing pending now
    assert calls == ["risky_action"]


def test_confirmation_expiry_prevents_a_late_yes_from_executing(audit_db, monkeypatch):
    monkeypatch.setattr(confirmation_mod, "PENDING_CONFIRMATION_TTL_SECONDS", 0.05)
    cmd, calls = _make_command("risky_action", PermissionLevel.HIGH_RISK)
    execute_command("do the thing", registry=[cmd])
    time.sleep(0.1)
    result = resolve_pending_confirmation(confirmed=True)
    assert calls == []
    assert "nothing waiting" in result.response.lower()


def test_a_failing_confirmed_action_is_reported_and_audited(audit_db):
    def boom(match, ctx):
        raise CommandError("could not do the risky thing")

    cmd = Command(
        name="failing_action", permission=PermissionLevel.HIGH_RISK,
        pattern=re.compile(r"do the thing"), handle=boom, description="failing action",
    )
    execute_command("do the thing", registry=[cmd])
    result = resolve_pending_confirmation(confirmed=True)
    assert not result.ok
    assert "could not do the risky thing" in result.error
    rows = _audit_rows()
    assert rows[-1]["result"] == "failed"
    assert rows[-1]["confirmed"] == 1


def test_requesting_a_second_gated_action_supersedes_and_audits_the_first(audit_db):
    cmd1, calls1 = _make_command("first_risky", PermissionLevel.HIGH_RISK, pattern=r"first risky thing")
    cmd2, calls2 = _make_command("second_risky", PermissionLevel.HIGH_RISK, pattern=r"second risky thing")
    registry = [cmd1, cmd2]

    execute_command("first risky thing", registry=registry)
    execute_command("second risky thing", registry=registry)
    result = resolve_pending_confirmation(confirmed=True)

    assert calls1 == []
    assert calls2 == ["second_risky"]
    rows = _audit_rows()
    superseded = [r for r in rows if r["result"] == "superseded"]
    assert len(superseded) == 1
    assert superseded[0]["tool_name"] == "first_risky"


# =====================================================================
# No alternate bypass path
# =====================================================================

def test_command_handle_is_called_from_exactly_one_place_in_the_app():
    """Regression guard for 'permission checks cannot be bypassed
    through alternate command paths': app/ai/orchestrator.py must be
    the sole caller of Command.handle() anywhere in app/."""
    import subprocess

    result = subprocess.run(
        ["git", "grep", "-n", r"\.handle(", "--", "app/"],
        cwd=str(Path(__file__).resolve().parents[1]),
        capture_output=True, text=True,
    )
    # git grep may not be available/initialized (no .git) -- fall back
    # to a plain recursive scan in that case.
    if result.returncode not in (0, 1) or "fatal" in (result.stderr or ""):
        app_dir = Path(__file__).resolve().parents[1] / "app"
        hits = []
        for py_file in app_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8", errors="ignore")
            for i, line in enumerate(text.splitlines(), 1):
                if ".handle(" in line:
                    hits.append(f"{py_file}:{i}")
    else:
        hits = [line for line in result.stdout.splitlines() if line.strip()]

    assert len(hits) == 1, f"expected exactly one call site, found: {hits}"
    assert "orchestrator.py" in hits[0]


def test_pipeline_and_wake_service_only_reach_commands_through_execute_command():
    """app/voice/pipeline.py must dispatch through
    app.ai.orchestrator.execute_command() -- never construct/call a
    Command directly."""
    import inspect

    import app.voice.pipeline as pipeline_mod

    source = inspect.getsource(pipeline_mod)
    assert "execute_command" in source
    assert ".handle(" not in source


# =====================================================================
# confirm_yes / confirm_no -- registry, permissions, phrasing precision
# =====================================================================

def test_confirm_commands_are_registered_and_safe():
    names = {c.name for c in COMMAND_REGISTRY}
    assert "confirm_yes" in names
    assert "confirm_no" in names
    assert DEFAULT_TOOL_LEVELS["confirm_yes"] == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["confirm_no"] == PermissionLevel.SAFE


@pytest.mark.parametrize("transcript", ["yes", "Yes", "confirm", "confirmed", "do it", "go ahead"])
def test_confirm_yes_matches_every_intended_phrasing(transcript):
    command, match = find_command(transcript)
    assert command is not None and command.name == "confirm_yes"


@pytest.mark.parametrize("transcript", ["no", "No", "cancel", "never mind", "nevermind"])
def test_confirm_no_matches_every_intended_phrasing(transcript):
    command, match = find_command(transcript)
    assert command is not None and command.name == "confirm_no"


@pytest.mark.parametrize(
    "transcript",
    [
        "no wait, open chrome instead",
        "yes please open chrome",
        "I know the answer",
        "open notepad",
        "yesterday was fine",
        "cancel my subscription please",
    ],
)
def test_confirm_patterns_never_match_a_longer_unrelated_sentence(transcript):
    """The whole point of anchoring confirm_yes/confirm_no: a real
    sentence that merely CONTAINS 'yes'/'no'/'cancel' must never
    misfire a confirmation resolution."""
    command, match = find_command(transcript)
    if command is not None:
        assert command.name not in ("confirm_yes", "confirm_no")


def test_confirm_yes_end_to_end_through_the_real_registry_and_orchestrator(audit_db):
    """One true end-to-end pass: a synthetic HIGH_RISK command, asked
    and confirmed entirely through execute_command() using the REAL
    confirm_yes Command from COMMAND_REGISTRY (not a hand-built one)."""
    cmd, calls = _make_command("real_registry_risky", PermissionLevel.HIGH_RISK)

    asked = execute_command("do the thing", registry=[cmd])
    assert asked.ok
    assert calls == []

    confirmed = execute_command("yes")  # real registry -- matches confirm_yes for real
    assert confirmed.ok
    assert calls == ["real_registry_risky"]


def test_confirm_no_end_to_end_through_the_real_registry_and_orchestrator(audit_db):
    cmd, calls = _make_command("real_registry_risky", PermissionLevel.HIGH_RISK)

    execute_command("do the thing", registry=[cmd])
    cancelled = execute_command("no")  # real registry -- matches confirm_no for real
    assert cancelled.ok
    assert calls == []
    assert "cancelled" in cancelled.response.lower()


# =====================================================================
# Registry-wide audit: no CONFIRM_REQUIRED/HIGH_RISK command is wired
# =====================================================================

def test_no_command_in_the_real_registry_is_confirm_required_or_high_risk():
    """As of Phase 12 through Phase 22, the enforcement mechanism exists
    and is proven (above), and exactly ONE command,
    episode_publish_request (CYBER SINGH COMMAND CENTER's publish
    trigger, Phase 25), had been wired above LOW_RISK -- protected by
    this exact mechanism. Phase 23 adds a second,
    episode_publish_platform_request (its multi-platform sibling, same
    protection); its own approval command, episode_approve_platform_publish,
    is deliberately SAFE (see app/publishing/approval.py: it can never
    itself publish, only validate-and-forward an already-pending
    action). Every other command must still be SAFE/LOW_RISK."""
    _confirm_required_names = {
        "episode_publish_request",
        "episode_publish_platform_request",
        "close_application",
        # 2026-09-25: they send a message AS the user -- a misheard
        # address/number must not go out without a spoken "haan".
        "email_send",
        "whatsapp_send",
    }
    for command in COMMAND_REGISTRY:
        if command.name in _confirm_required_names:
            assert command.permission == PermissionLevel.CONFIRM_REQUIRED
            continue
        assert not command.permission.requires_confirmation, (
            f"{command.name} is {command.permission.label} but IS wired to voice"
        )


def test_every_registry_command_permission_matches_default_tool_levels():
    for command in COMMAND_REGISTRY:
        assert command.name in DEFAULT_TOOL_LEVELS, f"{command.name} missing from DEFAULT_TOOL_LEVELS"
        assert command.permission == DEFAULT_TOOL_LEVELS[command.name]


# --------------------- regression: Phase 1-11 phrasing unchanged ---------------------

@pytest.mark.parametrize(
    "transcript,expected_name",
    [
        ("open chrome", "open_chrome"),
        ("system status", "system_status"),
        ("open the browser", "browser_open"),
        ("search for cats", "browser_search"),
        ("create a folder called notes in documents", "file_create_folder"),
        ("git status for cyber-laptop-agent", "automation_git_status"),
        ("prepare Cyber Singh episode 1", "episode_prepare"),
        ("prepare social posts for episode 1", "social_prepare_posts"),
        ("what do you remember", "memory_list"),
        ("forget my favorite project", "memory_forget"),
    ],
)
def test_phase12_addition_does_not_change_any_earlier_command_match(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == expected_name


def test_full_pytest_suite_regression_marker_placeholder():
    """Not a real regression check by itself (the full suite run does
    that) -- just documents that this file's own additions
    (confirm_yes/confirm_no) were the last in registry order as of
    Phase 12. Phase 15 appended episode_workspace_create, Phase 16
    appended episode_story_analyze, Phase 25 appended sixteen more
    CYBER SINGH COMMAND CENTER commands after them, Phase 23 appended
    two more (episode_publish_platform_request,
    episode_approve_platform_publish), Phase 24 appended three more
    (episode_cancel_platform_publish, episode_approval_status,
    episode_set_visibility), and the post-Phase-26 real-world JARVIS
    control layer appended three more (open_davinci,
    open_cyber_singh_folder, app_running_status), and the system hardware
    control layer appended ten more (volume and brightness controls ending
    with brightness_status), and Phase 4 appended JARVIS computer controls
    ending with open_approved_file, Phase 5 appended Smart Browser controls
    ending with browser_safe_fill, and Phase 6 appended Universal Knowledge
    web research (web_research) -- update this deliberately (never delete it)
    whenever a later addition appends its own new command."""
    names = [c.name for c in COMMAND_REGISTRY]
    assert names[-1] == "web_research"
    assert "confirm_yes" in names
    assert "confirm_no" in names
