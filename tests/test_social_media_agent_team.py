"""
Automated tests for NYRA: AI NATIVE SOCIAL MEDIA AGENT TEAM
- 8 Brand OS Worktree Folders & 27 Markdown Templates (`data/brand_os/` & `app/agents/brand_os.py`)
- 9 Agents (1 Orchestrator + 8 Departments in `app/agents/social_team.py`)
- 8 Event Playbooks ("When Something Happens")
- Approval Queue & Emergency Kill Switch
- Interactive 7-Zone Enterprise Board UI & HTTP Endpoints (`/social-agent`, `/api/social-agent/*`)
- Voice & HUD Command Triggers (`open_social_media_agent`, `generate_social_post`, `run_social_playbook`)
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.agents.brand_brain import (
    BRAND_BRAIN_ROOT,
    DEFAULT_BRAND_BRAIN_FILES,
    BrandBrainStore,
    get_brand_brain_store,
)
from app.agents.brand_os import (
    BRAND_OS_ROOT,
    DEFAULT_BRAND_OS_TEMPLATES,
    WORKTREE_FOLDERS,
    BrandOSStore,
    get_brand_os_store,
)
from app.agents.social_team import (
    PLAYBOOK_DEFINITIONS,
    SocialMediaAgentTeam,
    get_social_agent_team,
)
from app.ai.orchestrator import default_context, execute_command, find_command
from app.dashboard.server import app


# =====================================================================
# 1. Brand OS File System (8 Folders & 27 Markdown Templates)
# =====================================================================

def test_brand_os_eight_folders_and_27_markdown_templates_exist():
    store = get_brand_os_store()
    store.ensure_initialized()

    assert len(WORKTREE_FOLDERS) == 8
    assert len(DEFAULT_BRAND_OS_TEMPLATES) == 27

    expected_folders = [
        "brand-brain",
        "signals-seo",
        "content",
        "creative",
        "social",
        "reputation",
        "conversation",
        "reporting",
    ]
    folders = store.list_folders()
    assert [f["folder"] for f in folders] == expected_folders
    assert sum(f["file_count"] for f in folders) == 27

    for rel_path in DEFAULT_BRAND_OS_TEMPLATES:
        disk_file = BRAND_OS_ROOT / rel_path
        assert disk_file.exists(), f"Missing Brand OS template on disk: {disk_file}"
        content = store.read_worktree(rel_path)
        assert len(content.strip()) > 40, f"Brand OS template {rel_path} is unexpectedly empty"

    combined = store.combined_context()
    assert "cybersingh.in" in combined
    assert "@cyber_singh.official" in combined
    assert "Manjot Singh" in combined
    assert "CLAUDE.md" in combined


def test_brand_os_isolated_roundtrip_and_brand_brain_compat(tmp_path: Path):
    os_store = BrandOSStore(root_dir=tmp_path / "brand_os")
    assert len(os_store.list_worktrees()) == 27
    updated = os_store.write_worktree("brand-brain/CLAUDE.md", "# Updated Master Agent Rules\nStrict voice check.")
    assert updated["ok"] is True
    assert "Strict voice check." in os_store.read_worktree("brand-brain/CLAUDE.md")

    # Backwards-compatible 5-file BrandBrainStore check
    brain_store = get_brand_brain_store()
    brain_store.ensure_initialized()
    assert len(DEFAULT_BRAND_BRAIN_FILES) == 5
    for rel_path in DEFAULT_BRAND_BRAIN_FILES:
        assert (BRAND_BRAIN_ROOT / rel_path).exists()


# =====================================================================
# 2. The 9 Agents (1 Orchestrator + 8 Departments) & 7 Zones
# =====================================================================

def test_nine_agents_and_seven_zones_architecture(tmp_path: Path):
    os_store = BrandOSStore(root_dir=tmp_path / "brand_os")
    team = SocialMediaAgentTeam(brand_os_store=os_store)
    state = team.get_state()

    # 7 Zones
    assert len(state["zones"]) == 7
    assert state["knowledge_layer"]["total_folders"] == 8
    assert state["knowledge_layer"]["total_templates"] == 27

    # 9 Core Agents (1 Orchestrator + 8 Departments)
    roster = state["agents_roster"]
    assert len(roster) == 9
    assert roster[0]["name"] == "The Orchestrator"

    dept_names = [d["name"] for d in state["departments"]]
    assert dept_names == [
        "Search Visibility",
        "Market Radar",
        "Content Engine",
        "Creative Studio",
        "Publishing & Social",
        "Reviews & Reputation",
        "Leads & Conversations",
        "Results & ROI",
    ]


# =====================================================================
# 3. The 8 Interrupt Playbooks ("When Something Happens") & Kill Switch
# =====================================================================

def test_all_eight_interrupt_playbooks_execute_cleanly(tmp_path: Path):
    os_store = BrandOSStore(root_dir=tmp_path / "brand_os")
    team = SocialMediaAgentTeam(brand_os_store=os_store)

    expected_playbooks = [
        "search_demand_spikes",
        "competitor_drops_promo",
        "one_star_review_lands",
        "content_calendar_thin",
        "post_goes_viral",
        "ranking_drops_page",
        "ad_creative_fatigues",
        "dm_or_lead_at_11pm",
    ]
    assert list(PLAYBOOK_DEFINITIONS.keys()) == expected_playbooks

    for pb_id in expected_playbooks:
        res = team.run_playbook(pb_id)
        assert res["ok"] is True, f"Playbook {pb_id} failed"
        assert res["playbook"]["id"] == pb_id
        assert res["draft"]["playbook_id"] == pb_id
        assert res["draft"]["status"] == "PENDING_APPROVAL"
        assert res["draft"]["seo_score"] >= 90
        assert "PASSED" in res["draft"]["voice_check"]


def test_kill_switch_halts_pipeline_and_approvals_until_disengaged(tmp_path: Path):
    os_store = BrandOSStore(root_dir=tmp_path / "brand_os")
    team = SocialMediaAgentTeam(brand_os_store=os_store)

    # Engage Kill Switch
    ks_on = team.set_kill_switch(True)
    assert ks_on["ok"] is True
    assert ks_on["kill_switch"] is True

    blocked_run = team.run_pipeline("Blocked Topic")
    assert blocked_run["ok"] is False
    assert blocked_run["blocked_by_kill_switch"] is True

    blocked_approve = team.approve_draft("draft-initial")
    assert blocked_approve["ok"] is False
    assert blocked_approve["blocked_by_kill_switch"] is True

    # Disengage Kill Switch
    ks_off = team.set_kill_switch(False)
    assert ks_off["kill_switch"] is False

    resumed_run = team.run_pipeline("Cyber Singh Episode 9: Neural Override")
    assert resumed_run["ok"] is True
    draft_id = resumed_run["draft"]["id"]

    approved = team.approve_draft(draft_id)
    assert approved["ok"] is True
    assert approved["approved_draft"]["status"] == "APPROVED"


# =====================================================================
# 4. FastAPI Endpoints (`/social-agent` & `/api/social-agent/*`)
# =====================================================================

def test_social_agent_board_and_api_endpoints_return_200():
    client = TestClient(app)

    # Ensure kill switch is off before endpoint tests
    client.post("/api/social-agent/kill-switch", json={"active": False})

    # 1. GET /social-agent HTML command board
    page_resp = client.get("/social-agent")
    assert page_resp.status_code == 200
    html = page_resp.text
    assert "AI NATIVE SOCIAL MEDIA AGENT TEAM" in html
    assert "← NYRA CYBER HUD" in html
    assert 'id="approveModal"' in html
    assert 'id="templateModal"' in html
    assert 'closedby="any"' in html

    # 2. GET /api/social-agent/state
    state_resp = client.get("/api/social-agent/state")
    assert state_resp.status_code == 200
    state_json = state_resp.json()
    assert state_json["ok"] is True
    assert state_json["state"]["knowledge_layer"]["total_folders"] == 8
    assert state_json["state"]["knowledge_layer"]["total_templates"] == 27
    assert len(state_json["state"]["agents_roster"]) == 9
    assert len(state_json["state"]["playbooks"]) == 8

    # 3. POST /api/social-agent/playbook
    pb_resp = client.post(
        "/api/social-agent/playbook",
        json={"playbook_id": "post_goes_viral", "topic": "Cyber Singh Episode 9 Viral Reel"},
    )
    assert pb_resp.status_code == 200
    pb_json = pb_resp.json()
    assert pb_json["ok"] is True
    assert pb_json["playbook"]["id"] == "post_goes_viral"

    # 4. POST /api/social-agent/run
    run_resp = client.post(
        "/api/social-agent/run",
        json={"topic": "Is Retinol Worth It?"},
    )
    assert run_resp.status_code == 200
    run_json = run_resp.json()
    assert run_json["ok"] is True
    draft_id = run_json["draft"]["id"]

    # 5. POST /api/social-agent/approve
    approve_resp = client.post(
        "/api/social-agent/approve",
        json={"draft_id": draft_id},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["ok"] is True
    assert approve_resp.json()["approved_draft"]["status"] == "APPROVED"

    # 6. POST /api/social-agent/kill-switch toggle & reset
    ks_resp = client.post("/api/social-agent/kill-switch", json={"active": True})
    assert ks_resp.status_code == 200
    assert ks_resp.json()["kill_switch"] is True
    client.post("/api/social-agent/kill-switch", json={"active": False})


# =====================================================================
# 5. Voice & HUD Command Triggers (`app/ai/commands.py`)
# =====================================================================

def test_voice_triggers_open_social_media_agent():
    phrases = [
        "open social media agent",
        "social media agent kholo",
        "ਸੋਸ਼ਲ ਮੀਡੀਆ ਏਜੰਟ ਖੋਲ੍ਹੋ",
    ]
    for phrase in phrases:
        cmd, _ = find_command(phrase)
        assert cmd is not None, f"Failed to match phrase: {phrase!r}"
        assert cmd.name == "open_social_media_agent"

        ctx = default_context()
        ctx.open_url = MagicMock()
        res = execute_command(phrase, context=ctx)
        assert res.ok is True
        ctx.open_url.assert_called_once()
        assert ctx.open_url.call_args[0][0].endswith("/social-agent")
        assert "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ" in res.response


def test_voice_triggers_playbooks_and_generate_post():
    get_social_agent_team().set_kill_switch(False)

    playbook_phrases = [
        ("run viral post playbook", "post_goes_viral"),
        ("content calendar playbook chalao", "content_calendar_thin"),
        ("run search demand playbook", "search_demand_spikes"),
    ]
    for phrase, expected_pb_id in playbook_phrases:
        cmd, _ = find_command(phrase)
        assert cmd is not None, f"Failed to match playbook phrase: {phrase!r}"
        assert cmd.name == "run_social_playbook"

        res = execute_command(phrase, context=default_context())
        assert res.ok is True
        assert "ਪਲੇਬੁੱਕ" in res.response
        assert get_social_agent_team().get_state()["header"]["active_playbook"] == expected_pb_id

    post_phrases = [
        ("generate social post about Cyber Singh Episode 9", "cyber singh episode 9"),
        ("AI automation te post banao", "ai automation"),
        ("ਸਾਈਬਰ ਸਿੰਘ ਤੇ ਪੋਸਟ ਬਣਾਓ", "cyber singh"),
    ]
    for phrase, expected_topic_sub in post_phrases:
        cmd, _ = find_command(phrase)
        assert cmd is not None, f"Failed to match phrase: {phrase!r}"
        assert cmd.name == "generate_social_post"

        res = execute_command(phrase, context=default_context())
        assert res.ok is True
        assert "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ" in res.response
        latest_draft = get_social_agent_team().get_state()["approval_queue"][0]
        assert expected_topic_sub in latest_draft["topic"].lower()
