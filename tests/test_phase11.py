"""
Phase 11 tests: local memory (app/memory/tools.py), the new memory_*
CommandContext fields/commands in app/ai/commands.py, and privacy/
security regression tests proving memory can never persist a
credential-shaped key/value, that clear_all_memory() is never reachable
by voice, and that Phase 1-10 command matching is unaffected.

Uses a throwaway SQLite database (tmp_path) for every test --
app.core.database's DB_PATH is monkeypatched, so nothing here ever
touches the real data/cyber_ai.db.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY, CommandContext  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


@pytest.fixture
def memory_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


# =====================================================================
# app/memory/tools.py -- storage / retrieval / persistence
# =====================================================================

def test_remember_then_recall_round_trips(memory_db):
    from app.memory.tools import recall, remember

    remember("favorite editor", "vs code")
    assert recall("favorite editor") == "vs code"


def test_recall_returns_none_for_a_key_never_remembered(memory_db):
    from app.memory.tools import recall

    assert recall("nonexistent key") is None


def test_remember_overwrites_an_existing_key(memory_db):
    from app.memory.tools import recall, remember

    remember("favorite editor", "vim")
    remember("favorite editor", "vs code")
    assert recall("favorite editor") == "vs code"


def test_remember_persists_across_separate_calls(memory_db):
    """Real persistence, not an in-memory cache -- re-reads from the
    actual SQLite file."""
    from app.memory.tools import recall, remember

    remember("project", "cyber-laptop-agent")
    # A fresh read, exactly as a second, later voice command would do.
    assert recall("project") == "cyber-laptop-agent"


def test_memory_is_isolated_by_key(memory_db):
    """Storing under one key must never affect another -- basic
    isolation, not silent key collision."""
    from app.memory.tools import recall, remember

    remember("a", "1")
    remember("b", "2")
    assert recall("a") == "1"
    assert recall("b") == "2"


def test_list_memories_returns_every_stored_fact_sorted_by_key(memory_db):
    from app.memory.tools import list_memories, remember

    remember("zeta", "last")
    remember("alpha", "first")
    keys = [m["key"] for m in list_memories()]
    assert keys == ["alpha", "zeta"]


def test_list_memories_is_empty_when_nothing_stored(memory_db):
    from app.memory.tools import list_memories

    assert list_memories() == []


def test_each_memory_row_has_an_updated_at_timestamp(memory_db):
    from app.memory.tools import list_memories, remember

    remember("k", "v")
    assert list_memories()[0]["updated_at"]


# =====================================================================
# app/memory/tools.py -- deletion/retention
# =====================================================================

def test_forget_deletes_an_existing_key_and_returns_true(memory_db):
    from app.memory.tools import forget, recall, remember

    remember("k", "v")
    assert forget("k") is True
    assert recall("k") is None


def test_forget_a_nonexistent_key_returns_false_not_an_error(memory_db):
    from app.memory.tools import forget

    assert forget("never stored") is False


def test_forgetting_one_key_does_not_affect_others(memory_db):
    from app.memory.tools import forget, recall, remember

    remember("a", "1")
    remember("b", "2")
    forget("a")
    assert recall("a") is None
    assert recall("b") == "2"


def test_clear_all_memory_deletes_everything(memory_db):
    from app.memory.tools import clear_all_memory, list_memories, remember

    remember("a", "1")
    remember("b", "2")
    deleted = clear_all_memory()
    assert deleted == 2
    assert list_memories() == []


def test_clear_all_memory_on_an_empty_store_deletes_nothing(memory_db):
    from app.memory.tools import clear_all_memory

    assert clear_all_memory() == 0


# =====================================================================
# app/memory/tools.py -- privacy: no credential/secret persistence
# =====================================================================

@pytest.mark.parametrize(
    "key,value",
    [
        ("my password", "hunter2"),
        ("password", "x"),
        ("api_key", "sk-abc123"),
        ("api key", "sk-abc123"),
        ("apikey", "sk-abc123"),
        ("github token", "ghp_xxx"),
        ("my auth token", "xyz"),
        ("private key", "-----BEGIN KEY-----"),
        ("secret key", "abc"),
        ("credential", "x"),
        ("note", "my api key is sk-abc123"),  # secret embedded in the VALUE, not the key
        ("thing", "the refresh token is xyz"),
    ],
)
def test_remember_refuses_anything_that_looks_like_a_credential(memory_db, key, value):
    from app.memory.tools import MemoryError, remember

    with pytest.raises(MemoryError):
        remember(key, value)


@pytest.mark.parametrize(
    "key,value",
    [
        ("favorite project", "cyber-laptop-agent"),
        ("keyboard shortcut for save", "ctrl s"),
        ("pet name", "monkey"),
        ("key insight from the meeting", "test coverage matters"),
        ("favorite color", "blue"),
    ],
)
def test_remember_does_not_falsely_refuse_ordinary_facts(memory_db, key, value):
    from app.memory.tools import recall, remember

    remember(key, value)  # must not raise
    assert recall(key) == value


def test_a_refused_remember_never_reaches_the_database(memory_db):
    """A refused write must leave no trace -- not even a partial row."""
    from app.memory.tools import MemoryError, list_memories, remember

    with pytest.raises(MemoryError):
        remember("my password", "hunter2")
    assert list_memories() == []


# =====================================================================
# app/memory/tools.py -- input validation / failure behavior
# =====================================================================

def test_remember_rejects_an_empty_key(memory_db):
    from app.memory.tools import MemoryError, remember

    with pytest.raises(MemoryError):
        remember("", "value")


def test_remember_rejects_an_empty_value(memory_db):
    from app.memory.tools import MemoryError, remember

    with pytest.raises(MemoryError):
        remember("key", "")


def test_remember_rejects_a_key_over_the_length_cap(memory_db):
    from app.memory.tools import MAX_KEY_CHARS, MemoryError, remember

    with pytest.raises(MemoryError):
        remember("x" * (MAX_KEY_CHARS + 1), "value")


def test_remember_rejects_a_value_over_the_length_cap(memory_db):
    from app.memory.tools import MAX_VALUE_CHARS, MemoryError, remember

    with pytest.raises(MemoryError):
        remember("key", "y" * (MAX_VALUE_CHARS + 1))


def test_remember_accepts_a_value_exactly_at_the_length_cap(memory_db):
    from app.memory.tools import MAX_VALUE_CHARS, recall, remember

    remember("key", "y" * MAX_VALUE_CHARS)
    assert recall("key") == "y" * MAX_VALUE_CHARS


def test_recall_rejects_an_empty_key(memory_db):
    from app.memory.tools import MemoryError, recall

    with pytest.raises(MemoryError):
        recall("")


# =====================================================================
# CommandContext shape, registry, permissions
# =====================================================================

def test_command_context_gained_the_phase11_fields():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    assert {"memory_remember", "memory_recall", "memory_forget", "memory_list"} <= field_names


def test_command_context_has_no_clear_all_field():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    assert "memory_clear_all" not in field_names
    assert not any("clear" in name for name in field_names)


@pytest.mark.parametrize(
    "transcript,expected_name,expected_groups",
    [
        (
            "remember my favorite project is cyber-laptop-agent",
            "memory_remember",
            {"key": "my favorite project", "value": "cyber-laptop-agent"},
        ),
        (
            "what do you remember about my favorite project",
            "memory_recall",
            {"key": "my favorite project"},
        ),
        ("forget my favorite project", "memory_forget", {"key": "my favorite project"}),
        ("what do you remember", "memory_list", {}),
    ],
)
def test_registry_matches_each_memory_command(transcript, expected_name, expected_groups):
    command, match = find_command(transcript)
    assert command is not None, f"nothing matched {transcript!r}"
    assert command.name == expected_name
    got = match.groupdict()
    for key, value in expected_groups.items():
        assert got.get(key) == value


def test_memory_list_pattern_does_not_swallow_the_about_variant():
    """Regression guard for the negative-lookahead: 'what do you
    remember about X' must never match memory_list."""
    command, match = find_command("what do you remember about my project")
    assert command.name == "memory_recall"


def test_phase11_commands_are_appended_after_every_earlier_command():
    names = [c.name for c in COMMAND_REGISTRY]
    new_names = {"memory_remember", "memory_recall", "memory_forget", "memory_list"}
    first_index = min(i for i, n in enumerate(names) if n in new_names)
    earlier = set(names[:first_index])
    assert not (earlier & new_names)
    assert "social_prepare_posts" in earlier
    assert "automation_run_build" in earlier
    assert "file_move" in earlier
    assert "open_chrome" in earlier


@pytest.mark.parametrize(
    "name,permission",
    [
        ("memory_remember", PermissionLevel.LOW_RISK),
        ("memory_recall", PermissionLevel.SAFE),
        ("memory_forget", PermissionLevel.LOW_RISK),
        ("memory_list", PermissionLevel.SAFE),
    ],
)
def test_each_memory_command_has_the_expected_permission_level(name, permission):
    command = next(c for c in COMMAND_REGISTRY if c.name == name)
    assert command.permission == permission
    assert DEFAULT_TOOL_LEVELS[name] == permission
    assert not command.permission.requires_confirmation


def test_memory_clear_all_is_declared_confirm_required_and_unwired():
    assert DEFAULT_TOOL_LEVELS["memory_clear_all"] == PermissionLevel.CONFIRM_REQUIRED
    names = {c.name for c in COMMAND_REGISTRY}
    assert "memory_clear_all" not in names


@pytest.mark.parametrize(
    "transcript",
    [
        "clear all memory",
        "clear all my memory",
        "wipe my memory",
        "delete all memory",
        "forget everything",
        "clear memory",
    ],
)
def test_no_spoken_phrase_can_trigger_a_bulk_memory_wipe(transcript):
    command, match = find_command(transcript)
    assert command is None or command.name != "memory_clear_all"


# --------------------- regression: Phase 1-10 phrasing unchanged ---------------------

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
        ("check episode 1", "episode_status"),
        ("prepare social posts for episode 1", "social_prepare_posts"),
    ],
)
def test_phase11_addition_does_not_change_any_earlier_command_match(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == expected_name


# =====================================================================
# Handlers -- via execute_command() with a real tmp_path DB
# =====================================================================

def test_handler_remember_stores_and_confirms(memory_db):
    result = execute_command("remember my favorite editor is vs code")
    assert result.ok
    assert "favorite editor" in result.response
    assert "vs code" in result.response


def test_handler_recall_speaks_the_stored_value(memory_db):
    execute_command("remember my favorite editor is vs code")
    result = execute_command("what do you remember about my favorite editor")
    assert result.ok
    assert "vs code" in result.response


def test_handler_recall_speaks_clearly_when_nothing_stored(memory_db):
    result = execute_command("what do you remember about something random")
    assert result.ok
    assert "don't have anything remembered" in result.response


def test_handler_forget_removes_it(memory_db):
    execute_command("remember my favorite editor is vs code")
    result = execute_command("forget my favorite editor")
    assert result.ok
    assert "forgotten" in result.response
    recall_result = execute_command("what do you remember about my favorite editor")
    assert "don't have anything remembered" in recall_result.response


def test_handler_list_speaks_everything_remembered(memory_db):
    execute_command("remember my favorite editor is vs code")
    execute_command("remember my favorite project is cyber-laptop-agent")
    result = execute_command("what do you remember")
    assert result.ok
    assert "favorite editor" in result.response
    assert "favorite project" in result.response


def test_handler_list_speaks_clearly_when_empty(memory_db):
    result = execute_command("what do you remember")
    assert result.ok
    assert "don't have anything remembered yet" in result.response


def test_a_refused_remember_becomes_a_spoken_error_not_a_crash(memory_db):
    result = execute_command("remember my password is hunter2")
    assert not result.ok
    assert "credential" in result.error or "secret" in result.error


def test_end_to_end_remember_recall_forget_through_the_real_stack(memory_db):
    """One true end-to-end pass: real app/memory/tools.py, real
    default_context(), real tmp_path-sandboxed SQLite."""
    r1 = execute_command("remember the wifi network is cyberlab")
    assert r1.ok

    r2 = execute_command("what do you remember about the wifi network")
    assert r2.ok
    assert "cyberlab" in r2.response

    r3 = execute_command("forget the wifi network")
    assert r3.ok

    r4 = execute_command("what do you remember about the wifi network")
    assert "don't have anything remembered" in r4.response
