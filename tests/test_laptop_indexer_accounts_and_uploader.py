import pytest
from unittest.mock import patch, MagicMock

from app.knowledge.accounts import (
    EMAIL_ACCOUNTS_MAP,
    OFFICIAL_DOMAIN,
    NOTION_PORTFOLIO_PROJECTS,
    SOCIAL_MEDIA_CHANNELS,
    redact_secrets,
    format_accounts_summary_punjabi,
    format_email_map_punjabi,
    format_domain_renewal_punjabi,
    format_web_projects_punjabi,
    format_replit_projects_punjabi,
)
from app.ai.brain import match_local_punjabi_brain_topic
from app.files.laptop_indexer import LaptopIndexer, get_laptop_indexer
from app.agents.social_publisher import SocialMediaPublisher, get_social_publisher
from app.ai.commands import COMMAND_REGISTRY, CommandContext
from app.ai.orchestrator import default_context


def test_accounts_knowledge_base():
    """Verify all 6 notebook accounts, domain renewal, 8 web projects, and secret redaction."""
    # 6 accounts
    assert "manjots357@gmail.com" in EMAIL_ACCOUNTS_MAP
    assert "cybersinghai0506@gmail.com" in EMAIL_ACCOUNTS_MAP
    assert "manjot8503@gmail.com" in EMAIL_ACCOUNTS_MAP
    assert "cybersingh0517@gmail.com" in EMAIL_ACCOUNTS_MAP
    assert "dailysmarttips0517@gmail.com" in EMAIL_ACCOUNTS_MAP
    assert "Gadgetgurugg95@gmail.com" in EMAIL_ACCOUNTS_MAP

    # Official domain
    assert OFFICIAL_DOMAIN["domain"] == "cybersingh.in"
    assert "2027" in OFFICIAL_DOMAIN["renewal_date"]
    assert OFFICIAL_DOMAIN["owner_email"] == "manjots357@gmail.com"

    # 8 practical web projects
    practical = NOTION_PORTFOLIO_PROJECTS["web_projects"]
    assert len(practical) == 8
    names = [p["name"] for p in practical]
    assert any("SKS Gym" in n for n in names)
    assert any("SRAN Medical" in n for n in names)
    assert any("Shehnaaz Hair" in n for n in names)
    assert any("Heaven Beauty Salon" in n for n in names)
    assert any("Rook Saloon" in n for n in names)
    assert any("Surrey Hills" in n for n in names)
    assert any("Hill Cafe Resort" in n for n in names)
    assert any("Cyber Singh Portfolio" in n for n in names)

    # Redact secrets
    data = {"email": "test@test.com", "password": "supersecretpassword", "token": "abc123xyz"}
    sanitized = redact_secrets(data)
    assert sanitized["password"] == "[REDACTED]"
    assert sanitized["token"] == "[REDACTED]"
    assert sanitized["email"] == "test@test.com"

    # Punjabi formatters
    assert "manjots357@gmail.com" in format_accounts_summary_punjabi()
    assert "27 ਅਕਤੂਬਰ 2027" in format_domain_renewal_punjabi()
    assert "8 ਪ੍ਰੈਕਟੀਕਲ ਵੈੱਬ ਪ੍ਰੋਜੈਕਟਸ" in format_web_projects_punjabi()
    assert "Replit" in format_replit_projects_punjabi()
    assert "Google AI Studio" in format_email_map_punjabi()


def test_brain_local_interception_of_accounts():
    """Verify local brain matches accounts and domain queries without contacting cloud AI."""
    domain_reply = match_local_punjabi_brain_topic("domain kadon renew hona")
    assert domain_reply is not None
    assert "cybersingh.in" in domain_reply
    assert "2027" in domain_reply

    email_reply = match_local_punjabi_brain_topic("kis account te kehri email lagi hai")
    assert email_reply is not None
    assert "manjots357@gmail.com" in email_reply

    web_reply = match_local_punjabi_brain_topic("mere web projects dasso")
    assert web_reply is not None
    assert "SKS Gym" in web_reply or "ਪ੍ਰੈਕਟੀਕਲ" in web_reply

    replit_reply = match_local_punjabi_brain_topic("replit accounts dasso")
    assert replit_reply is not None
    assert "Replit" in replit_reply

    accounts_reply = match_local_punjabi_brain_topic("mere saare accounts dasso")
    assert accounts_reply is not None
    assert "manjots357@gmail.com" in accounts_reply


def test_laptop_indexer(tmp_path):
    """Verify laptop indexer scans folders, filters exclusions, and provides search."""
    # Create mock directory structure
    d1 = tmp_path / "Documents"
    d1.mkdir()
    (d1 / "project_notes.txt").write_text("NYRA test notes", encoding="utf-8")

    sub_proj = tmp_path / "my_project"
    sub_proj.mkdir()
    (sub_proj / "app.py").write_text("print('hello')", encoding="utf-8")

    # Excluded folder
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    (venv_dir / "secret.py").write_text("pass", encoding="utf-8")

    indexer = LaptopIndexer(home_dir=tmp_path)
    count = indexer.index_laptop()
    assert count >= 2

    # Check .venv was excluded
    all_found = indexer.search("")
    paths = [item.path for item in all_found]
    assert not any(".venv" in p for p in paths)

    # Test search
    res = indexer.search("project_notes")
    assert len(res) >= 1
    assert "project_notes.txt" in res[0].name

    # Test Punjabi listing
    punjabi_listing = indexer.list_folders_and_projects_punjabi()
    assert "ਫ਼ੋਲਡਰ" in punjabi_listing or "ਪ੍ਰੋਜੈਕਟਸ" in punjabi_listing


def test_laptop_indexer_find_and_open(tmp_path):
    """Verify find_and_open_path resolves target items."""
    d = tmp_path / "Documents"
    d.mkdir(exist_ok=True)
    test_file = d / "resume_cyber.pdf"
    test_file.write_text("PDF content", encoding="utf-8")

    indexer = LaptopIndexer(home_dir=tmp_path)
    indexer.index_laptop()

    with patch("os.startfile", create=True) as mock_startfile:
        ok, path, msg = indexer.find_and_open_path("resume_cyber")
        assert ok is True
        mock_startfile.assert_called_once()


def test_social_media_publisher():
    """Verify social publisher prepares clipboard, drafts folder, and platform URL."""
    pub = SocialMediaPublisher()

    with patch("webbrowser.open") as mock_browser, patch("os.startfile", create=True) as mock_startfile:
        res = pub.upload_post("instagram", caption="Test post #CyberSingh", open_folder=True, open_browser_url=True)
        assert res["ok"] is True
        assert res["platform"] == "instagram"
        assert res["url"] == "https://www.instagram.com/"
        mock_browser.assert_called_once_with("https://www.instagram.com/")
        mock_startfile.assert_called_once()
        assert "Instagram" in res["message"]


def test_all_9_commands_registered_and_executable():
    """Verify all 9 new commands match and execute properly via COMMAND_REGISTRY."""
    ctx = default_context()

    command_queries = {
        "notebook_accounts": "mere saare accounts dasso",
        "notebook_emails": "kis account te kehri email lagi hai",
        "domain_renewal": "domain kadon renew hona",
        "notebook_web_projects": "mere web projects dasso",
        "notebook_replit": "replit accounts dasso",
        "open_instagram_accounts": "instagram accounts kholo",
        "list_laptop_folders": "mere laptop ch kehre folders te projects ne",
        "open_laptop_item": "open folder Desktop",
        "social_media_upload": "instagram te post upload karo",
    }

    for cmd_name, query in command_queries.items():
        matched_cmd = None
        matched_match = None
        for cmd in COMMAND_REGISTRY:
            m = cmd.match(query)
            if m:
                matched_cmd = cmd
                matched_match = m
                break

        assert matched_cmd is not None, f"Query '{query}' failed to match any command"
        assert matched_cmd.name == cmd_name, f"Query '{query}' matched '{matched_cmd.name}' instead of '{cmd_name}'"

        # Execute handler (mocking OS popups/browsers for side-effect commands)
        with patch("webbrowser.open"), patch("os.startfile", create=True):
            reply = matched_cmd.handle(matched_match, ctx)
            assert isinstance(reply, str)
            assert len(reply) > 5


def test_api_endpoints_accounts_laptop_and_social_upload():
    """Verify REST API endpoints for accounts summary, laptop search, and social upload."""
    from fastapi.testclient import TestClient
    from app.dashboard.server import app

    client = TestClient(app)

    # 1. Accounts Summary API
    res = client.get("/api/accounts/summary")
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    acc = data["accounts"]
    assert "cybersingh.in" in acc["domain"]["domain"]
    assert "manjots357@gmail.com" in acc["emails"]
    assert len(acc["portfolio"]["web_projects"]) == 8

    # 2. Laptop Files Search API
    res_laptop = client.get("/api/laptop/files?q=desktop")
    assert res_laptop.status_code == 200
    data_laptop = res_laptop.json()
    assert data_laptop["ok"] is True
    assert isinstance(data_laptop["results"], list)

    # 3. Social Upload API
    with patch("webbrowser.open"), patch("os.startfile", create=True):
        res_upload = client.post(
            "/api/social/upload",
            json={"platform": "instagram", "caption": "Test from API", "open_folder": False, "open_browser_url": False},
        )
        assert res_upload.status_code == 200
        data_upload = res_upload.json()
        assert data_upload["ok"] is True
        assert data_upload["platform"] == "instagram"
        assert "Instagram" in data_upload["message"]

