"""
Tests for Phase 6 — 3D Second Brain visualization engine.

Covers:
  - Node building (memory, command, conversation)
  - Keyword extraction
  - Connection inference
  - Graph generation
  - Stats endpoint
  - Voice command patterns
  - INFORMATIONAL_COMMANDS inclusion
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Ensure the project root is importable
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ===========================================================================
# Keyword extraction
# ===========================================================================

class TestKeywordExtraction:
    def test_extracts_meaningful_words(self):
        from app.brain3d.engine import _extract_keywords
        words = _extract_keywords("personal memory about dark mode preference")
        assert "personal" in words
        assert "memory" in words
        assert "dark" in words
        assert "mode" in words
        assert "preference" in words

    def test_removes_stop_words(self):
        from app.brain3d.engine import _extract_keywords
        words = _extract_keywords("the quick brown fox and the lazy dog")
        assert "the" not in words
        assert "and" not in words
        # "quick", "brown", "lazy" should be kept (5+ chars)
        assert "quick" in words
        assert "brown" in words

    def test_handles_empty(self):
        from app.brain3d.engine import _extract_keywords
        assert _extract_keywords("") == set()
        assert _extract_keywords("a b") == set()  # too short


# ===========================================================================
# Node builders
# ===========================================================================

class TestBuildMemoryNodes:
    @patch("app.memory.manager.get_personal_memory_store")
    def test_builds_from_memories(self, mock_store_fn):
        from app.brain3d.engine import _build_memory_nodes

        mock_store = MagicMock()
        mock_record = MagicMock()
        mock_record.memory_id = "test123"
        mock_record.content = "User prefers dark mode for coding"
        mock_record.category = MagicMock(value="PREFERENCE")
        mock_record.importance = 4
        mock_store.list_memories.return_value = [mock_record]
        mock_store_fn.return_value = mock_store

        nodes = _build_memory_nodes()
        assert len(nodes) == 1
        assert nodes[0].node_type == "memory"
        assert nodes[0].group == "preference"
        assert "dark" in nodes[0].keywords

    @patch("app.memory.manager.get_personal_memory_store")
    def test_empty_store(self, mock_store_fn):
        from app.brain3d.engine import _build_memory_nodes

        mock_store = MagicMock()
        mock_store.list_memories.return_value = []
        mock_store_fn.return_value = mock_store

        nodes = _build_memory_nodes()
        assert nodes == []

    @patch("app.memory.manager.get_personal_memory_store", side_effect=Exception("no db"))
    def test_handles_import_error(self, _):
        from app.brain3d.engine import _build_memory_nodes
        nodes = _build_memory_nodes()
        assert nodes == []


class TestBuildCommandNodes:
    @patch("app.ai.commands.COMMAND_REGISTRY", new_callable=lambda: MagicMock)
    def test_builds_from_registry(self, mock_reg):
        # We can't easily mock the import, so test via generate_brain_graph
        from app.brain3d.engine import _build_command_nodes

        with patch("app.ai.commands.COMMAND_REGISTRY", [
            MagicMock(name="tell_time", description="tells the time", permission=MagicMock(label="SAFE")),
        ]):
            nodes = _build_command_nodes()
            assert len(nodes) >= 1
            assert nodes[0].node_type == "command"


class TestBuildConversationNodes:
    @patch("app.voice.conversation_state.conversation_state")
    def test_builds_from_turns(self, mock_cs):
        from app.brain3d.engine import _build_conversation_nodes

        mock_cs.snapshot.return_value = {
            "turns": [
                {"text": "time ki hoyi", "role": "user"},
                {"text": "Sir, raat de 11 vaj ke 30 minute hoye ne", "role": "nyra"},
            ]
        }
        nodes = _build_conversation_nodes()
        assert len(nodes) == 2
        assert nodes[0].node_type == "conversation"
        assert nodes[0].group == "user"
        assert nodes[1].group == "nyra"


# ===========================================================================
# Connection builder
# ===========================================================================

class TestBuildConnections:
    def test_finds_connections_by_overlap(self):
        from app.brain3d.engine import BrainNode, _build_connections

        a = BrainNode(id="a", label="A", node_type="memory", group="long_term",
                       keywords={"python", "coding", "dark", "mode"})
        b = BrainNode(id="b", label="B", node_type="command", group="safe",
                       keywords={"python", "script", "coding", "run"})
        c = BrainNode(id="c", label="C", node_type="conversation", group="user",
                       keywords={"weather", "forecast", "rain"})

        edges = _build_connections([a, b, c], min_overlap=2)
        assert len(edges) == 1
        assert edges[0].source == "a" and edges[0].target == "b"

    def test_no_connections_below_threshold(self):
        from app.brain3d.engine import BrainNode, _build_connections

        a = BrainNode(id="a", label="A", node_type="memory", group="x",
                       keywords={"alpha"})
        b = BrainNode(id="b", label="B", node_type="command", group="x",
                       keywords={"beta"})

        edges = _build_connections([a, b], min_overlap=2)
        assert len(edges) == 0

    def test_respects_max_edges(self):
        from app.brain3d.engine import BrainNode, _build_connections

        nodes = [
            BrainNode(id=f"n{i}", label=f"N{i}", node_type="memory", group="x",
                       keywords={"shared", "words", "common", f"unique{i}"})
            for i in range(10)
        ]
        edges = _build_connections(nodes, min_overlap=2, max_edges=5)
        assert len(edges) <= 5


# ===========================================================================
# Full graph generation
# ===========================================================================

class TestGenerateBrainGraph:
    @patch("app.brain3d.engine._build_conversation_nodes", return_value=[])
    @patch("app.brain3d.engine._build_command_nodes", return_value=[])
    @patch("app.brain3d.engine._build_memory_nodes", return_value=[])
    def test_empty_graph(self, _m, _c, _cv):
        from app.brain3d.engine import generate_brain_graph
        result = generate_brain_graph()
        assert result["nodes"] == []
        assert result["edges"] == []
        assert result["stats"]["total_nodes"] == 0

    @patch("app.brain3d.engine._build_conversation_nodes", return_value=[])
    @patch("app.brain3d.engine._build_command_nodes")
    @patch("app.brain3d.engine._build_memory_nodes")
    def test_graph_with_data(self, mock_mem, mock_cmd, _cv):
        from app.brain3d.engine import BrainNode, generate_brain_graph

        mock_mem.return_value = [
            BrainNode(id="m1", label="Memory 1", node_type="memory", group="long_term",
                       keywords={"python", "coding"})
        ]
        mock_cmd.return_value = [
            BrainNode(id="c1", label="Tell Time", node_type="command", group="safe",
                       keywords={"tell", "time"})
        ]

        result = generate_brain_graph()
        assert result["stats"]["total_nodes"] == 2
        assert result["stats"]["memory_nodes"] == 1
        assert result["stats"]["command_nodes"] == 1


# ===========================================================================
# Stats
# ===========================================================================

class TestGetBrainStats:
    @patch("app.voice.conversation_state.conversation_state")
    @patch("app.ai.commands.COMMAND_REGISTRY", [1, 2, 3])
    @patch("app.memory.manager.get_personal_memory_store")
    def test_returns_counts(self, mock_store_fn, mock_cs):
        from app.brain3d.engine import get_brain_stats

        mock_store = MagicMock()
        mock_store.list_memories.return_value = [1, 2]
        mock_store_fn.return_value = mock_store
        mock_cs.snapshot.return_value = {"turns": [1, 2, 3, 4, 5]}

        stats = get_brain_stats()
        assert stats["memory_nodes"] == 2
        assert stats["command_nodes"] == 3
        assert stats["conversation_nodes"] == 5


# ===========================================================================
# Voice command patterns
# ===========================================================================

class TestBrainCommandPatterns:
    @pytest.fixture(autouse=True)
    def _load_registry(self):
        from app.ai.commands import COMMAND_REGISTRY
        self.registry = {c.name: c for c in COMMAND_REGISTRY}

    @pytest.mark.parametrize("phrase", [
        "brain dikhaa",
        "brain show",
        "show brain",
        "show my brain",
        "3d brain open",
        "3d brain dikhaa",
        "second brain show",
        "brain khol",
    ])
    def test_brain_show_patterns(self, phrase):
        cmd = self.registry["brain_show"]
        assert cmd.pattern.search(phrase), f"Pattern should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "brain status",
        "brain kitne nodes",
        "brain kinne nodes",
        "3d brain status",
        "second brain status",
    ])
    def test_brain_status_patterns(self, phrase):
        cmd = self.registry["brain_status"]
        assert cmd.pattern.search(phrase), f"Pattern should match: {phrase!r}"


# ===========================================================================
# Handlers
# ===========================================================================

class TestBrainHandlers:
    @patch("app.core.config.settings")
    def test_brain_show_handler(self, mock_settings):
        from app.ai.commands import COMMAND_REGISTRY
        mock_settings.port = 7777
        cmd = next(c for c in COMMAND_REGISTRY if c.name == "brain_show")
        match = cmd.pattern.search("brain dikhaa")
        result = cmd.handle(match, MagicMock())
        assert "7777" in result
        assert "brain3d" in result

    @patch("app.brain3d.engine.get_brain_stats")
    def test_brain_status_handler(self, mock_stats):
        from app.ai.commands import COMMAND_REGISTRY
        mock_stats.return_value = {
            "memory_nodes": 5, "command_nodes": 30,
            "conversation_nodes": 10, "total_nodes": 45,
        }
        cmd = next(c for c in COMMAND_REGISTRY if c.name == "brain_status")
        match = cmd.pattern.search("brain status")
        result = cmd.handle(match, MagicMock())
        assert "45" in result or "Total" in result


# ===========================================================================
# INFORMATIONAL_COMMANDS inclusion
# ===========================================================================

class TestPhase6InInformationalCommands:
    def test_brain_commands_in_informational(self):
        from app.ai.conversation import INFORMATIONAL_COMMANDS
        for name in ("brain_show", "brain_status"):
            assert name in INFORMATIONAL_COMMANDS, f"{name} missing from INFORMATIONAL_COMMANDS"


# ===========================================================================
# No collisions with existing commands
# ===========================================================================

class TestNoCollisions:
    def test_unique_command_names(self):
        from app.ai.commands import COMMAND_REGISTRY
        names = [c.name for c in COMMAND_REGISTRY]
        assert len(names) == len(set(names)), f"Duplicate command names: {[n for n in names if names.count(n) > 1]}"

    def test_brain_patterns_dont_steal_other_commands(self):
        from app.ai.commands import COMMAND_REGISTRY
        brain_cmds = {c.name: c for c in COMMAND_REGISTRY if c.name.startswith("brain_")}
        other_cmds = [c for c in COMMAND_REGISTRY if not c.name.startswith("brain_")]

        for bc_name, bc in brain_cmds.items():
            for oc in other_cmds:
                # Test a few typical phrases for the other command
                # This is a sanity check — not exhaustive
                test_phrases = {
                    "tell_time": "time ki hoyi",
                    "volume_up": "volume vadha",
                    "focus_start": "focus mode shuru kar",
                    "email_inbox": "email padh",
                    "drive_list": "drive files",
                }
                phrase = test_phrases.get(oc.name)
                if phrase:
                    assert not bc.pattern.search(phrase), \
                        f"brain_{bc_name} pattern steals '{phrase}' from {oc.name}"
