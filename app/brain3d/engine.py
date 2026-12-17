"""
Cyber Phase 6: 3D Second-Brain visualization engine.

Generates the node-graph data that powers the Three.js 3D brain UI.
Three node types form the neural network:

  - **Memory nodes** (blue): personal memories from PersonalMemoryStore
  - **Command nodes** (green): registered voice commands from COMMAND_REGISTRY
  - **Conversation nodes** (purple): recent conversation turns

Connections are inferred by keyword overlap between nodes — the more
shared words, the stronger the link (thicker edge in the visualization).

All data is read-only; the engine never modifies memory, commands, or
conversation state.

Voice commands:
  - "brain dikhaa" / "show brain"  → open 3D brain URL in browser
  - "brain status"                 → node/connection counts summary
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.logging_setup import get_logger

logger = get_logger("brain3d.engine")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class BrainNode:
    """A single node in the 3D brain graph."""
    id: str
    label: str
    node_type: str          # "memory" | "command" | "conversation"
    group: str              # sub-category for coloring
    size: float = 1.0       # relative importance / weight
    detail: str = ""        # tooltip / inspect text
    keywords: set[str] = field(default_factory=set, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "type": self.node_type,
            "group": self.group,
            "size": round(self.size, 2),
            "detail": self.detail,
        }


@dataclass
class BrainEdge:
    """A connection between two brain nodes."""
    source: str
    target: str
    weight: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "weight": round(self.weight, 2),
        }


# ---------------------------------------------------------------------------
# Keyword extraction (lightweight, no external deps)
# ---------------------------------------------------------------------------

_STOP_WORDS = frozenset({
    "the", "and", "for", "are", "but", "not", "you", "all", "can", "her",
    "was", "one", "our", "out", "has", "have", "had", "this", "that",
    "with", "from", "they", "been", "said", "will", "each", "make",
    "like", "just", "over", "such", "take", "than", "them", "very",
    "some", "into", "most", "other", "its", "also", "more", "these",
    "about", "would", "could", "should", "there", "their", "what",
    "when", "which", "who", "how", "your", "karo", "kar", "kari",
    "nahi", "nai", "hai", "hain", "vich", "naal", "tuhade", "mera",
    "mere", "sir", "check", "show", "dikhaa", "status",
})


def _extract_keywords(text: str) -> set[str]:
    """Pull meaningful words (3+ chars, lowered, stop-words removed)."""
    words = set(re.findall(r"\b[a-z0-9_]{3,}\b", text.lower()))
    return words - _STOP_WORDS


# ---------------------------------------------------------------------------
# Node builders
# ---------------------------------------------------------------------------

def _build_memory_nodes() -> list[BrainNode]:
    """Build nodes from the personal memory store."""
    try:
        from app.memory.manager import get_personal_memory_store, MemoryCategory
        store = get_personal_memory_store()
        records = store.list_memories(active_only=True)
    except Exception as exc:
        logger.warning("Could not load memory nodes: %s", exc)
        return []

    nodes: list[BrainNode] = []
    for rec in records:
        cat = rec.category.value if hasattr(rec.category, "value") else str(rec.category)
        keywords = _extract_keywords(rec.content)
        # Size scales with importance (1-5 → 0.6-1.4)
        size = 0.6 + (rec.importance / 5.0) * 0.8

        nodes.append(BrainNode(
            id=f"mem_{rec.memory_id}",
            label=rec.content[:60] + ("..." if len(rec.content) > 60 else ""),
            node_type="memory",
            group=cat.lower(),
            size=size,
            detail=rec.content,
            keywords=keywords,
        ))

    return nodes


def _build_command_nodes() -> list[BrainNode]:
    """Build nodes from COMMAND_REGISTRY."""
    try:
        from app.ai.commands import COMMAND_REGISTRY
    except Exception as exc:
        logger.warning("Could not load command nodes: %s", exc)
        return []

    nodes: list[BrainNode] = []
    for cmd in COMMAND_REGISTRY:
        perm = cmd.permission.label if hasattr(cmd.permission, "label") else str(cmd.permission)
        keywords = _extract_keywords(f"{cmd.name} {cmd.description}")
        # Higher-risk commands are slightly bigger
        size = 0.8
        if "HIGH" in perm.upper():
            size = 1.2
        elif "LOW" in perm.upper():
            size = 1.0

        nodes.append(BrainNode(
            id=f"cmd_{cmd.name}",
            label=cmd.name.replace("_", " ").title(),
            node_type="command",
            group=perm.lower().replace(" ", "_"),
            size=size,
            detail=f"{cmd.description} [{perm}]",
            keywords=keywords,
        ))

    return nodes


def _build_conversation_nodes(max_turns: int = 20) -> list[BrainNode]:
    """Build nodes from recent conversation turns."""
    try:
        from app.voice.conversation_state import conversation_state
        snap = conversation_state.snapshot()
        turns = snap.get("turns", [])
    except Exception as exc:
        logger.warning("Could not load conversation nodes: %s", exc)
        return []

    nodes: list[BrainNode] = []
    recent = turns[-max_turns:] if len(turns) > max_turns else turns

    for i, turn in enumerate(recent):
        text = turn.get("text", "")
        role = turn.get("role", "user")
        keywords = _extract_keywords(text)
        label = text[:50] + ("..." if len(text) > 50 else "")

        nodes.append(BrainNode(
            id=f"conv_{i}_{role}",
            label=label,
            node_type="conversation",
            group=role,
            size=0.7 if role == "user" else 0.6,
            detail=text,
            keywords=keywords,
        ))

    return nodes


# ---------------------------------------------------------------------------
# Connection builder
# ---------------------------------------------------------------------------

def _build_connections(
    nodes: list[BrainNode],
    min_overlap: int = 2,
    max_edges: int = 200,
) -> list[BrainEdge]:
    """
    Infer connections by keyword overlap between node pairs.
    A minimum of `min_overlap` shared keywords is required.
    Edges are capped at `max_edges` (strongest first).
    """
    edges: list[BrainEdge] = []

    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i], nodes[j]
            overlap = a.keywords & b.keywords
            if len(overlap) >= min_overlap:
                weight = math.log2(len(overlap) + 1)
                edges.append(BrainEdge(source=a.id, target=b.id, weight=weight))

    # Sort strongest first, cap
    edges.sort(key=lambda e: e.weight, reverse=True)
    return edges[:max_edges]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_brain_graph() -> dict[str, Any]:
    """
    Build the full 3D brain graph: nodes + connections.
    Returns a dict ready to be JSON-serialized for the frontend.
    """
    memory_nodes = _build_memory_nodes()
    command_nodes = _build_command_nodes()
    conversation_nodes = _build_conversation_nodes()

    all_nodes = memory_nodes + command_nodes + conversation_nodes
    connections = _build_connections(all_nodes)

    return {
        "nodes": [n.to_dict() for n in all_nodes],
        "edges": [e.to_dict() for e in connections],
        "stats": {
            "total_nodes": len(all_nodes),
            "memory_nodes": len(memory_nodes),
            "command_nodes": len(command_nodes),
            "conversation_nodes": len(conversation_nodes),
            "connections": len(connections),
        },
    }


def get_brain_stats() -> dict[str, Any]:
    """Quick stats without building full graph (lighter weight)."""
    try:
        from app.memory.manager import get_personal_memory_store
        store = get_personal_memory_store()
        mem_count = len(store.list_memories(active_only=True))
    except Exception:
        mem_count = 0

    try:
        from app.ai.commands import COMMAND_REGISTRY
        cmd_count = len(COMMAND_REGISTRY)
    except Exception:
        cmd_count = 0

    try:
        from app.voice.conversation_state import conversation_state
        conv_count = len(conversation_state.snapshot().get("turns", []))
    except Exception:
        conv_count = 0

    return {
        "memory_nodes": mem_count,
        "command_nodes": cmd_count,
        "conversation_nodes": min(conv_count, 20),
        "total_nodes": mem_count + cmd_count + min(conv_count, 20),
    }


def get_brain_status_text() -> str:
    """Punjabi-formatted brain status for voice commands."""
    stats = get_brain_stats()
    return (
        f"3D Brain status Sir:\n"
        f"Memory nodes: {stats['memory_nodes']}\n"
        f"Command nodes: {stats['command_nodes']}\n"
        f"Conversation nodes: {stats['conversation_nodes']}\n"
        f"Total nodes: {stats['total_nodes']}\n"
        f"Brain visualization ready aa — dashboard te jaake dekh sakde ho."
    )
