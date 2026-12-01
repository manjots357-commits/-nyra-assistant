import json
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

from app.files.deep_indexer import DeepLaptopIndexer, categorize_path, get_deep_indexer
from app.automation.whatsapp_sender import (
    normalize_phone_number,
    resolve_recipient_phone,
    get_contacts,
    save_contact,
    copy_file_to_windows_clipboard,
    send_whatsapp_media_or_message,
)
from app.automation.chrome_bridge import (
    get_chrome_executable,
    launch_url_in_chrome,
    open_whatsapp_web,
    open_social_platform,
)
from app.ai.commands import COMMAND_REGISTRY
from app.ai.orchestrator import default_context


def test_categorize_path(tmp_path):
    """Verify file categorization logic."""
    img = tmp_path / "photo.png"
    img.write_text("fake")
    assert categorize_path(img) == "image"

    vid = tmp_path / "clip.mp4"
    vid.write_text("fake")
    assert categorize_path(vid) == "video"

    doc = tmp_path / "notes.pdf"
    doc.write_text("fake")
    assert categorize_path(doc) == "document"

    code = tmp_path / "main.py"
    code.write_text("fake")
    assert categorize_path(code) == "code"

    folder = tmp_path / "my_folder"
    folder.mkdir()
    assert categorize_path(folder) == "folder"


def test_deep_indexer_sqlite_storage_and_search(tmp_path):
    """Verify SQLite-backed file indexer, category filtering and ranking."""
    db_file = tmp_path / "test_index.db"
    mock_home = tmp_path / "user_home"
    mock_home.mkdir()

    # Create mock directory structure
    pics = mock_home / "Pictures"
    pics.mkdir()
    (pics / "Cyber_Singh_Portrait.png").write_text("img1")
    (pics / "landscape.jpg").write_text("img2")

    docs = mock_home / "Documents"
    docs.mkdir()
    (docs / "Cyber_Singh_Contract.pdf").write_text("doc1")
    (docs / "budget.xlsx").write_text("doc2")

    indexer = DeepLaptopIndexer(db_path=db_file, home_dir=mock_home, roots=[mock_home])
    count = indexer.index_laptop(max_depth=3)
    assert count >= 4

    # Search for 'Cyber'
    cyber_results = indexer.search("Cyber")
    assert len(cyber_results) >= 2

    # Category filtered search
    images_only = indexer.find_images("Cyber")
    assert len(images_only) == 1
    assert "Cyber_Singh_Portrait.png" in images_only[0]["name"]

    docs_only = indexer.search("Cyber", category="document")
    assert len(docs_only) == 1
    assert "Cyber_Singh_Contract.pdf" in docs_only[0]["name"]


def test_last_found_media_session_state(tmp_path):
    """Verify session state tracking for 'ਇਹ ਇਮੇਜ' / 'this image' continuity."""
    db_file = tmp_path / "test_media.db"
    indexer = DeepLaptopIndexer(db_path=db_file, home_dir=tmp_path)

    test_img = tmp_path / "hero_avatar.png"
    test_img.write_text("image bytes")

    # Set active image
    indexer.set_last_found_image(str(test_img))
    last_img = indexer.get_last_found_image()
    assert last_img is not None
    assert last_img["name"] == "hero_avatar.png"
    assert last_img["path"] == str(test_img.resolve())

    # find_and_open_media updates session state
    with patch("os.startfile", create=True) as mock_startfile:
        ok, path, msg, item = indexer.find_and_open_media(str(test_img))
        assert ok is True
        mock_startfile.assert_called_once()
        assert indexer.get_last_found_image()["name"] == "hero_avatar.png"


def test_whatsapp_phone_normalization_and_contacts(tmp_path):
    """Verify contact lookup and 10-digit Indian phone normalization (+91 prefix)."""
    assert normalize_phone_number("9876543210") == "919876543210"
    assert normalize_phone_number("+91 98765-43210") == "919876543210"
    assert normalize_phone_number("nine eight seven six five four three two one zero") == "919876543210"

    # Contact lookup
    with patch("app.automation.whatsapp_sender.get_contacts", return_value={"Manjot": "919876543210", "Client": "1234567890"}):
        phone, label = resolve_recipient_phone("Manjot")
        assert phone == "919876543210"
        assert label == "Manjot"

        phone_direct, label_direct = resolve_recipient_phone("9876543210")
        assert phone_direct == "919876543210"


def test_whatsapp_sender_chained_this_image(tmp_path):
    """
    Verify chained flow:
    User searches/opens image -> session sets last_found_image ->
    WhatsApp sender resolves 'ਇਹ ਇਮੇਜ' / 'this image' and attaches it via clipboard.
    """
    img_file = tmp_path / "Cyber_Singh_Art.png"
    img_file.write_text("fake png")

    # Seed deep indexer with active image
    indexer = get_deep_indexer()
    indexer.set_last_found_image(str(img_file))

    with patch("app.automation.whatsapp_sender.copy_file_to_windows_clipboard", return_value=True) as mock_clip, \
         patch("app.automation.whatsapp_sender.launch_url_in_chrome", return_value=(True, "Opened in Chrome")) as mock_chrome:

        res = send_whatsapp_media_or_message(
            target_phone_or_name="9876543210",
            file_path="this",
            auto_paste=False,
        )

        assert res["ok"] is True
        assert res["phone"] == "919876543210"
        assert res["file_name"] == "Cyber_Singh_Art.png"
        assert res["clipboard_copied"] is True
        assert res["chrome_opened"] is True
        assert "919876543210" in res["url"]
        mock_clip.assert_called_once()
        mock_chrome.assert_called_once()
        assert "ਕਲਿੱਪਬੋਰਡ" in res["message"]


def test_chrome_bridge_launcher():
    """Verify Chrome bridge locates executable and opens WhatsApp and social platforms."""
    chrome_path = get_chrome_executable()
    # On Windows this machine has Chrome installed
    assert chrome_path is not None
    assert chrome_path.is_file()

    with patch("subprocess.Popen") as mock_popen:
        ok, msg = launch_url_in_chrome("https://web.whatsapp.com/")
        assert ok is True
        mock_popen.assert_called_once()

    with patch("app.automation.chrome_bridge.launch_url_in_chrome") as mock_launch:
        open_whatsapp_web(phone="919876543210", message="Sat Sri Akal")
        mock_launch.assert_called_once()
        url = mock_launch.call_args[0][0]
        assert "web.whatsapp.com/send?phone=919876543210" in url
        assert "text=" in url


def test_all_voice_and_text_commands_matching_and_execution(tmp_path):
    """Verify matching and execution of all new Image and WhatsApp commands."""
    ctx = default_context()
    dummy_img = tmp_path / "Cyber_Singh_Hero.png"
    dummy_img.write_text("img")

    get_deep_indexer().set_last_found_image(str(dummy_img))

    command_queries = {
        "find_image": "find image Cyber Singh",
        "find_image_punjabi": "ਨਾਇਰਾ, Cyber Singh ਵਾਲੀ ਇਮੇਜ ਕੱਢੋ",
        "whatsapp_send_this_image": "ਇਹ ਇਮੇਜ 9876543210 ਵਟਸਐਪ ਨੰਬਰ ਤੇ ਸੈਂਡ ਕਰੋ",
        "whatsapp_send_this_image_en": "send this image to 9876543210 on whatsapp",
        "whatsapp_send_named_media": "whatsapp te Manjot nu report photo bhejo",
        "whatsapp_open_chrome": "whatsapp kholo",
    }

    expected_cmd_names = {
        "find_image": "find_image",
        "find_image_punjabi": "find_image",
        "whatsapp_send_this_image": "whatsapp_send_this_image",
        "whatsapp_send_this_image_en": "whatsapp_send_this_image",
        "whatsapp_send_named_media": "whatsapp_send_named_media",
        "whatsapp_open_chrome": "open_url",  # plain open goes through the generic, focus-aware open_url
    }

    for key, query in command_queries.items():
        matched_cmd = None
        matched_match = None
        for cmd in COMMAND_REGISTRY:
            m = cmd.match(query)
            if m:
                matched_cmd = cmd
                matched_match = m
                break

        assert matched_cmd is not None, f"Query '{query}' failed to match"
        assert matched_cmd.name == expected_cmd_names[key], f"Query '{query}' matched '{matched_cmd.name}' instead of '{expected_cmd_names[key]}'"

        # Execute handler with mocked external processes
        with patch("os.startfile", create=True), \
             patch("subprocess.Popen"), \
             patch("subprocess.run", return_value=MagicMock(returncode=0)), \
             patch("webbrowser.open"):
            reply = matched_cmd.handle(matched_match, ctx)
            assert isinstance(reply, str)
            assert len(reply) > 5


def test_server_rest_api_endpoints():
    """Verify FastAPI endpoints: search, last-found, send-file, and contacts."""
    from fastapi.testclient import TestClient
    from app.dashboard.server import app

    client = TestClient(app)

    # 1. Files deep search
    res_search = client.get("/api/files/search?q=cyber&limit=5")
    assert res_search.status_code == 200
    data_search = res_search.json()
    assert data_search["ok"] is True
    assert isinstance(data_search["results"], list)

    # 2. Files last-found
    res_last = client.get("/api/files/last-found")
    assert res_last.status_code == 200
    data_last = res_last.json()
    assert data_last["ok"] is True

    # 3. WhatsApp Contacts API
    res_contacts = client.get("/api/contacts")
    assert res_contacts.status_code == 200
    assert "Manjot" in res_contacts.json()["contacts"]

    res_add_contact = client.post("/api/contacts", json={"name": "TestFriend", "phone": "9999888877"})
    assert res_add_contact.status_code == 200
    assert "TestFriend" in res_add_contact.json()["contacts"]

    # 4. WhatsApp Send File API
    with patch("app.automation.whatsapp_sender.copy_file_to_windows_clipboard", return_value=True), \
         patch("app.automation.whatsapp_sender.launch_url_in_chrome", return_value=(True, "Chrome opened")):
        res_send = client.post(
            "/api/whatsapp/send-file",
            json={
                "phone_or_name": "9876543210",
                "file_path": "this",
                "message": "Sat Sri Akal",
                "auto_paste": False,
            },
        )
        assert res_send.status_code == 200
        data_send = res_send.json()
        assert data_send["ok"] is True
        assert data_send["phone"] == "919876543210"
        assert "WhatsApp" in data_send["message"]
