"""
Automated tests for the official `CLAUDE.md` AI Social Media Team Specification (`data/social_team/` & `app/agents/social_team.py`)
and Part 2 Unlocked Microphone 5.5s Recording Window (`app/voice/wakeword.py`).
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.agents.brand_os import BrandOSStore
from app.agents.social_team import (
    ALLOWED_DRAFT_CHANNELS,
    DEFAULT_AGENT_FILES,
    DEFAULT_COMMAND_FILES,
    OWNER_REQUIRED_FILES,
    SOCIAL_TEAM_ROOT,
    SocialMediaAgentTeam,
)
from app.dashboard.server import app
from app.voice.wakeword import WhisperWakeWordProvider


def _make_team(tmp_path: Path) -> SocialMediaAgentTeam:
    os_store = BrandOSStore(root_dir=tmp_path / "brand_os")
    ws_dir = tmp_path / "social_team"
    return SocialMediaAgentTeam(brand_os_store=os_store, workspace_dir=ws_dir)


# ============================================================================
# 0. Workspace Layout (`CLAUDE.md`, `README.md`, `.claude/agents`, `.claude/commands`, `owner/`)
# ============================================================================

def test_social_team_workspace_structure_on_disk(tmp_path: Path):
    team = _make_team(tmp_path)
    ws = team.workspace_dir

    # Check both isolated workspace and default data/social_team/ exist on disk
    for root in (ws, SOCIAL_TEAM_ROOT):
        assert (root / "CLAUDE.md").exists()
        assert (root / "README.md").exists()
        for owner_f in OWNER_REQUIRED_FILES:
            assert (root / "owner" / owner_f).exists()
        for agent_f in DEFAULT_AGENT_FILES:
            assert (root / ".claude" / "agents" / agent_f).exists()
        for cmd_f in DEFAULT_COMMAND_FILES:
            assert (root / ".claude" / "commands" / cmd_f).exists()
        assert (root / "drafts" / "briefs").is_dir()
        assert (root / "queue" / "needs-your-ok.md").exists()
        assert (root / "queue" / "held-for-voice-review.md").exists()
        assert (root / "logs" / "activity.md").exists()


# ============================================================================
# 1. Rule Zero — File-Based Kill Switch (`owner/STOP`)
# ============================================================================

def test_rule_zero_owner_stop_halts_everything(tmp_path: Path):
    team = _make_team(tmp_path)
    ws = team.workspace_dir

    # Count existing drafts before creating owner/STOP
    drafts_before = list((ws / "drafts").glob("*.md"))

    # Human creates owner/STOP directly on disk
    stop_file = ws / "owner" / "STOP"
    stop_file.write_text("STOP", encoding="utf-8")
    assert team.is_stop_present() is True

    # Attempt to run pipeline while owner/STOP exists
    res = team.run_pipeline("Blocked Campaign Topic")
    assert res["ok"] is False
    assert res["blocked_by_kill_switch"] is True
    assert res["stopped_by_owner_stop"] is True

    # Verify zero new drafts were written
    drafts_after = list((ws / "drafts").glob("*.md"))
    assert len(drafts_after) == len(drafts_before)

    # Verify exact line appended to logs/activity.md:
    # YYYY-MM-DD HH:MM | orchestrator | stopped: owner/STOP present | owner/STOP
    activity_lines = (ws / "logs" / "activity.md").read_text(encoding="utf-8").strip().splitlines()
    last_line = activity_lines[-1]
    assert re.match(
        r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2} \| orchestrator \| stopped: owner/STOP present \| owner/STOP$",
        last_line,
    ), f"Unexpected log format: {last_line!r}"

    # Removing owner/STOP via set_kill_switch(False) resumes operation
    team.set_kill_switch(False)
    assert not stop_file.exists()
    res_resumed = team.run_pipeline("Resumed Cyber Singh Campaign")
    assert res_resumed["ok"] is True


# ============================================================================
# 2. The Owner Gates (`owner/*.md`, `OVER CAP`, and Mandatory Owner Approval)
# ============================================================================

def test_owner_gates_and_mandatory_approval(tmp_path: Path):
    team = _make_team(tmp_path)
    ws = team.workspace_dir

    # A. Agents are strictly forbidden from writing to owner/
    with pytest.raises(PermissionError):
        team.write_workspace_file("owner/brand-voice.md", "hacked", by_owner=False)

    # B. If any owner/*.md file contains `[FILL IN: ...]`, orchestrator stops and asks owner to fill it
    positioning_file = ws / "owner" / "positioning.md"
    original_positioning = positioning_file.read_text(encoding="utf-8")
    positioning_file.write_text("# Positioning\nTarget audience: [FILL IN: ideal customer]\n", encoding="utf-8")

    incomplete_res = team.run_pipeline("Test Incomplete Owner Gate")
    assert incomplete_res["ok"] is False
    assert incomplete_res["blocked_by_owner_gate"] is True
    assert incomplete_res["incomplete_file"] == "owner/positioning.md"

    # Restore owner/positioning.md
    positioning_file.write_text(original_positioning, encoding="utf-8")

    # C. Gate #4: Spend exceeding owner/budget-cap.md ($50.00) is queued in queue/needs-your-ok.md with OVER CAP
    over_cap_res = team.run_pipeline(
        "High Budget LinkedIn Ad Blitz",
        channel="linkedin",
        spend_usd=125.00,
    )
    assert over_cap_res["ok"] is True
    assert over_cap_res["draft"]["over_cap"] is True
    needs_ok_text = (ws / "queue" / "needs-your-ok.md").read_text(encoding="utf-8")
    assert "[OVER CAP]" in needs_ok_text
    assert "OVER CAP: Proposed spend $125.00 exceeds owner/budget-cap.md limit ($50.00)" in needs_ok_text

    # D. Gate #5: [VERIFY], 1-star review reply, price/offer, or naming a real person ALWAYS go to queue/needs-your-ok.md
    verify_res = team.run_pipeline(
        "Case Study for Client Rajesh Sharma with $299 offer [VERIFY]",
        playbook_id="one_star_review_lands",
        channel="gbp",
        is_negative_review=True,
        names_person=True,
        mentions_price_or_offer=True,
    )
    assert verify_res["ok"] is True
    reasons = verify_res["gate_evaluation"]["reasons"]
    assert any("negative / 1-star review" in r for r in reasons)
    assert any("real person or customer" in r for r in reasons)
    assert any("price, discount, or promotional offer" in r for r in reasons)
    assert any("[VERIFY]" in r for r in reasons)

    needs_ok_text_after = (ws / "queue" / "needs-your-ok.md").read_text(encoding="utf-8")
    assert verify_res["draft"]["id"] in needs_ok_text_after
    assert "- [ ] Approve" in needs_ok_text_after
    assert "- [ ] Reject" in needs_ok_text_after


# ============================================================================
# 3. Draft Naming, Versioning (`-v2`), Front Matter, Voice Review & Approval Done Queue
# ============================================================================

def test_draft_naming_versioning_and_front_matter(tmp_path: Path):
    team = _make_team(tmp_path)
    ws = team.workspace_dir

    topic = "Cyber Singh Neural Voice Unlock Architecture"
    res1 = team.run_pipeline(topic, channel="linkedin")
    assert res1["ok"] is True
    draft1_rel = res1["draft"]["draft_file"]
    draft1_path = ws / draft1_rel
    assert draft1_path.exists()

    # Check naming pattern: drafts/YYYY-MM-DD-<channel>-<slug>.md
    # where <channel> is in ALLOWED_DRAFT_CHANNELS and <slug> is 3 to 6 lowercase words joined with hyphens
    m1 = re.match(r"^drafts/(\d{4}-\d{2}-\d{2})-([a-z]+)-([a-z0-9-]+)\.md$", draft1_rel)
    assert m1 is not None, f"Draft path {draft1_rel!r} did not match convention"
    channel_part = m1.group(2)
    slug_part = m1.group(3)
    assert channel_part in ALLOWED_DRAFT_CHANNELS
    slug_words = slug_part.split("-")
    assert 3 <= len(slug_words) <= 6, f"Expected 3-6 words in slug, got {slug_words}"

    # Check YAML front matter contains channel, brief, voice_check, sources
    content1 = draft1_path.read_text(encoding="utf-8")
    assert content1.startswith("---\n")
    front_matter = content1.split("---\n")[1]
    assert "channel: linkedin" in front_matter
    assert "brief: drafts/briefs/" in front_matter
    assert "voice_check: pass" in front_matter
    assert "sources:" in front_matter

    # Running a second version with the same topic and channel NEVER overwrites the first — creates `-v2.md`
    res2 = team.run_pipeline(topic, channel="linkedin")
    assert res2["ok"] is True
    draft2_rel = res2["draft"]["draft_file"]
    assert draft2_rel != draft1_rel
    assert draft2_rel.endswith("-v2.md"), f"Expected -v2.md suffix, got {draft2_rel}"
    assert draft1_path.exists()
    assert (ws / draft2_rel).exists()

    # Voice check failure routes to queue/held-for-voice-review.md with exact rule broken
    res_fail = team.run_pipeline("Aggressive Hard Sell Promo", channel="instagram", force_voice_fail=True)
    assert res_fail["ok"] is True
    assert res_fail["draft"]["status"] == "HELD_FOR_VOICE_REVIEW"
    held_md = (ws / "queue" / "held-for-voice-review.md").read_text(encoding="utf-8")
    assert res_fail["draft"]["id"] in held_md
    assert "Rule Broken:" in held_md

    # Approving draft1 moves it to ## Done at the bottom of queue/needs-your-ok.md with `- [x] Approve`
    draft1_id = res1["draft"]["id"]
    app_res = team.approve_draft(draft1_id)
    assert app_res["ok"] is True
    needs_ok_md = (ws / "queue" / "needs-your-ok.md").read_text(encoding="utf-8")
    done_section = needs_ok_md.split("## Done", 1)[1]
    assert draft1_id in done_section
    assert "- [x] Approve" in done_section


# ============================================================================
# 4. Activity Log Format (`YYYY-MM-DD HH:MM | <agent> | <action> | <file>`)
# ============================================================================

def test_activity_log_format(tmp_path: Path):
    team = _make_team(tmp_path)
    ws = team.workspace_dir

    team.run_playbook("a-post-goes-viral", "Cyber Singh Viral Reel Part 2")
    log_text = (ws / "logs" / "activity.md").read_text(encoding="utf-8")
    lines = [ln for ln in log_text.splitlines() if ln.strip()]
    assert len(lines) >= 5

    line_pattern = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2} \| [a-z0-9_-]+ \| .+ \| .+$")
    for ln in lines:
        assert line_pattern.match(ln), f"Activity log line did not match CLAUDE.md format: {ln!r}"

    # Also test FastAPI workspace-file & reject endpoints
    client = TestClient(app)
    client.post("/api/social-agent/kill-switch", json={"active": False})
    ws_resp = client.get("/api/social-agent/workspace-file", params={"path": "CLAUDE.md"})
    assert ws_resp.status_code == 200
    assert "Rule Zero" in ws_resp.json()["content"]


# ============================================================================
# 5. Unlocked Mic 5.5s Window & Direct Command Execution (`app/voice/wakeword.py`)
# ============================================================================

def test_unlocked_mic_55s_window_and_direct_command():
    fake_audio = np.ones((16000 * 3,), dtype=np.float32) * 0.05
    mock_rec = MagicMock(return_value=fake_audio)
    mock_stt = MagicMock()
    mock_stt.transcribe.return_value = "calculator kholo"
    provider = WhisperWakeWordProvider(record_fn=mock_rec, stt_provider=mock_stt)

    with patch("app.voice.speaker_verify.is_boot_unlocked", return_value=True):
        matched = provider.listen_once()

    assert mock_rec.called
    args, kwargs = mock_rec.call_args
    # Window grew from 5.5s/700ms to 12s/1200ms so a short pause no longer
    # cuts a full command off (see test_unlocked_mic_flow.py).
    assert args[0] == 12.0
    assert kwargs["dynamic"] is True
    assert kwargs["silence_timeout_ms"] == 1200
    assert kwargs["initial_timeout_s"] == 1.5
    assert matched is True
    assert provider.last_transcript == "calculator kholo"
