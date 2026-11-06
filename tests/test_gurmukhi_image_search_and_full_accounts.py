"""
Tests for Gurmukhi/Punjabi image & file search transliteration,
deep indexer multi-folder resolution, and full master notebook accounts registry.
"""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.ai.brain import build_local_punjabi_brain_reply
from app.ai.commands import COMMAND_REGISTRY, CommandContext
from app.files.deep_indexer import (
    DeepLaptopIndexer,
    expand_search_terms,
    transliterate_indic_to_latin,
)
from app.knowledge.accounts import (
    build_full_accounts_markdown,
    format_accounts_summary_punjabi,
    format_full_master_accounts_summary_punjabi,
    format_web_projects_punjabi,
    get_connected_accounts_metadata,
)


# =====================================================================
# 1. Phonetic Transliteration & Alias Expansion Tests
# =====================================================================

def test_transliterate_indic_to_latin() -> None:
    # Gurmukhi
    t1 = transliterate_indic_to_latin("ਸਾਈਬਰ ਸਿੰਘ")
    assert "singh" in t1

    # Unknown term transliteration
    t2 = transliterate_indic_to_latin("ਪੋਸਟਰ")
    assert "p" in t2 and "r" in t2


def test_expand_search_terms_gurmukhi_cyber_singh() -> None:
    # 1. "ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ"
    terms1 = expand_search_terms("ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ")
    assert "cyber singh" in terms1 or "cybersingh" in terms1
    assert "cyber" in terms1
    assert "singh" in terms1

    # 2. "ਨਾਇਰਾ ਮੈਨੂੰ ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ"
    terms2 = expand_search_terms("ਨਾਇਰਾ ਮੈਨੂੰ ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ")
    assert "cyber singh" in terms2 or "cybersingh" in terms2

    # 3. "ਹੈਵਨ ਬਿਊਟੀ ਸੈਲੂਨ"
    terms3 = expand_search_terms("ਹੈਵਨ ਬਿਊਟੀ ਸੈਲੂਨ")
    assert "heaven beauty" in terms3 or "heaven salon" in terms3 or "heaven" in terms3

    # 4. "ਜਿਮ"
    terms4 = expand_search_terms("ਜਿਮ ਦੀ ਫੋਟੋ")
    assert "gym" in terms4 or "sks" in terms4


# =====================================================================
# 2. Deep Indexer Gurmukhi Query & Image Resolution
# =====================================================================

def test_deep_indexer_finds_english_image_from_gurmukhi(tmp_path: Path) -> None:
    # Create mock folder structure:
    # tmp_path / "Cyber Singh Posters" / "cyber_singh_hero.png"
    # tmp_path / "Other" / "logo.png"
    posters_dir = tmp_path / "Cyber Singh Posters"
    posters_dir.mkdir(parents=True)
    img_file = posters_dir / "cyber_singh_hero.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    db_path = tmp_path / "test_index.db"
    indexer = DeepLaptopIndexer(db_path=db_path, home_dir=tmp_path, roots=[tmp_path])
    count = indexer.index_laptop(max_items=100, max_depth=3)
    assert count >= 1

    # Search with Gurmukhi query
    results = indexer.search("ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ", category="image")
    assert len(results) >= 1
    top_match = results[0]
    assert "cyber_singh" in top_match["name"].lower() or "cyber singh" in top_match["full_path"].lower()

    # Find and open media with os.startfile mocked
    with patch("os.startfile", return_value=None) as mock_startfile:
        ok, path_out, msg, item = indexer.find_and_open_media("ਨਾਇਰਾ ਮੈਨੂੰ ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ", category="image")
        assert ok is True
        assert "cyber_singh_hero.png" in path_out
        assert "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ" in msg
        assert item is not None
        mock_startfile.assert_called_once_with(str(img_file))

    # Verify session continuity: last_found_image is set
    last_img = indexer.get_last_found_image()
    assert last_img is not None
    assert "cyber_singh_hero.png" in last_img["path"]


def test_deep_indexer_path_matching_for_nested_image(tmp_path: Path) -> None:
    # An image named generic "photo.png" inside a "cyber-singh" folder
    cs_dir = tmp_path / "cyber-singh-assets"
    cs_dir.mkdir(parents=True)
    nested_img = cs_dir / "photo.png"
    nested_img.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    db_path = tmp_path / "test_nested_index.db"
    indexer = DeepLaptopIndexer(db_path=db_path, home_dir=tmp_path, roots=[tmp_path])
    indexer.index_laptop(max_items=100, max_depth=3)

    results = indexer.search("ਸਾਈਬਰ ਸਿੰਘ", category="image")
    assert len(results) >= 1
    assert any("cyber-singh" in r["full_path"].lower() for r in results)


# =====================================================================
# 3. Master Notebook Accounts Registry (All 27+ Items)
# =====================================================================

def test_full_master_accounts_summary_contents() -> None:
    spoken = format_full_master_accounts_summary_punjabi()
    md = build_full_accounts_markdown()

    # All 6 Emails
    assert "manjots357@gmail.com" in spoken
    assert "cybersinghai0506@gmail.com" in spoken
    assert "manjot8503@gmail.com" in spoken
    assert "cybersingh0517@gmail.com" in spoken
    assert "dailysmarttips0517@gmail.com" in spoken
    assert "Gadgetgurugg95@gmail.com" in spoken

    assert "manjots357@gmail.com" in md
    assert "cybersinghai0506@gmail.com" in md
    assert "manjot8503@gmail.com" in md
    assert "cybersingh0517@gmail.com" in md
    assert "dailysmarttips0517@gmail.com" in md
    assert "Gadgetgurugg95@gmail.com" in md

    # Both Instagram handles
    assert "@cyber_singh.official" in spoken
    assert "@canva_by_mr.writer" in spoken
    assert "@cyber_singh.official" in md
    assert "@canva_by_mr.writer" in md

    # All 3 YouTube Channels
    assert "Param World AI" in spoken
    assert "Cyber Singh" in spoken
    assert "Daily Smart Tips" in spoken
    assert "Param World AI" in md
    assert "Cyber Singh" in md
    assert "Daily Smart Tips" in md

    # Domain Renewal
    assert "cybersingh.in" in spoken
    assert "2027" in spoken
    assert "cybersingh.in" in md
    assert "27 October 2027" in md

    # All 8 Practical Web Projects
    assert "SKS Gym" in spoken
    assert "SRAN Medical Store" in spoken
    assert "Shehnaaz Hair & Beauty Salon" in spoken
    assert "Heaven Beauty Salon" in spoken
    assert "3D Website Saloon" in spoken or "Rook Saloon" in spoken
    assert "Surrey Hills Cafe" in spoken
    assert "Hill Cafe Resort" in spoken
    assert "Cyber Singh Portfolio" in spoken

    for proj in [
        "SKS Gym", "SRAN Medical Store", "Shehnaaz Hair & Beauty Salon",
        "Heaven Beauty Salon", "Rook Saloon", "Surrey Hills Cafe",
        "Hill Cafe Resort", "Cyber Singh Portfolio"
    ]:
        assert proj in md

    # 5 AI Projects
    assert "NYRA" in spoken
    assert "Cyber AI Assistant" in spoken
    assert "Cyber Singh AI Super Hero" in spoken
    assert "AI Trading Tool" in spoken
    assert "AI Powered Digital Solutions" in spoken

    assert "NYRA - AI Assistant" in md
    assert "Cyber AI Assistant" in md
    assert "Cyber Singh AI Super Hero" in md
    assert "AI Trading Tool" in md
    assert "AI Powered Digital Solutions" in md


def test_connected_accounts_metadata_completeness() -> None:
    meta = get_connected_accounts_metadata()
    emails = meta["emails"]
    assert len(emails) >= 6
    assert "manjots357@gmail.com" in emails
    assert "cybersinghai0506@gmail.com" in emails
    assert "manjot8503@gmail.com" in emails
    assert "cybersingh0517@gmail.com" in emails
    assert "dailysmarttips0517@gmail.com" in emails
    assert "Gadgetgurugg95@gmail.com" in emails

    assert meta["domain"]["domain"] == "cybersingh.in"
    assert "2027" in meta["domain"]["renewal_date"]

    portfolio = meta["portfolio"]
    assert len(portfolio["web_projects"]) == 8
    assert len(portfolio["ai_projects"]) == 5


# =====================================================================
# 4. Command Registry & Voice Commands Matching
# =====================================================================

def test_commands_find_image_gurmukhi() -> None:
    ctx = MagicMock(spec=CommandContext)

    with patch("os.startfile", return_value=None):
        # 1. "ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ"
        matched = False
        for cmd in COMMAND_REGISTRY:
            m = cmd.pattern.search("ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ")
            if m:
                matched = True
                assert cmd.name == "find_image"
                resp = cmd.handle(m, ctx)
                assert isinstance(resp, str)
                break
        assert matched is True

        # 2. "ਨਾਇਰਾ ਮੈਨੂੰ ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ"
        matched_naira = False
        for cmd in COMMAND_REGISTRY:
            m = cmd.pattern.search("ਨਾਇਰਾ ਮੈਨੂੰ ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ")
            if m:
                matched_naira = True
                assert cmd.name == "find_image"
                resp = cmd.handle(m, ctx)
                assert isinstance(resp, str)
                break
        assert matched_naira is True


def test_commands_user_social_media_and_accounts() -> None:
    ctx = MagicMock(spec=CommandContext)

    queries = [
        "ਤੁਹਾਨੂੰ ਮੇਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਬਾਰੇ ਕੀ-ਕੀ ਪਤਾ ਵਾ",
        "ਮੇਰੇ ਸਾਰੇ ਅਕਾਊਂਟਸ ਦੱਸੋ",
        "ਮੇਰੀਆਂ ਸਾਰੀਆਂ ਆਈਡੀਆਂ ਦੱਸੋ",
        "mere saare accounts dasso",
    ]

    for q in queries:
        matched = False
        for cmd in COMMAND_REGISTRY:
            m = cmd.pattern.search(q)
            if m and cmd.name in ("user_social_media", "notebook_accounts"):
                matched = True
                resp = cmd.handle(m, ctx)
                assert "manjots357@gmail.com" in resp
                assert "cybersinghai0506@gmail.com" in resp
                assert "@cyber_singh.official" in resp
                assert "cybersingh.in" in resp
                assert "SKS Gym" in resp
                break
        assert matched is True, f"Failed to match command for query: {q}"


# =====================================================================
# 5. Local Brain Fallback Completeness
# =====================================================================

def test_local_brain_accounts_and_social_media() -> None:
    resp1 = build_local_punjabi_brain_reply("ਤੁਹਾਨੂੰ ਮੇਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਬਾਰੇ ਕੀ-ਕੀ ਪਤਾ ਵਾ")
    assert "manjots357@gmail.com" in resp1
    assert "@cyber_singh.official" in resp1
    assert "SKS Gym" in resp1

    resp2 = build_local_punjabi_brain_reply("ਮੇਰੇ ਸਾਰੇ ਅਕਾਊਂਟਸ ਦੱਸੋ")
    assert "manjots357@gmail.com" in resp2
    assert "cybersingh0517@gmail.com" in resp2
    assert "2027" in resp2
