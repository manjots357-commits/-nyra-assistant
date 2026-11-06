"""Regression test suite for the 3 exact screenshot bugs observed between 07:25 PM and 07:31 PM.

Bug 1 (07:27 PM): "ਸਾਈਬਰ ਸਿੰਘ ਦੀ reference image desktop ਤੋਂ ਲੱਭੋ"
- Must NOT trigger about_cyber_singh bio
- Must trigger file/image search and find/open reference image on Desktop

Bug 2 (07:30 PM): "Naira, wake up and verify my voice. ਨਾਇਰਾ, ਮੇਰੇ PC ਦੇ E ਫੋਲਡਰ ਵਿੱਚ ਕਿਹੜੀਆਂ-ਕਿਹੜੀਆਂ ਫਾਈਲਾਂ ਪਈਆਂ ਵਾ?"
- Must strip the wake/verify prefix, unlock speaker verification, and execute the trailing command
- Must list actual contents of E:\\ (or folder) without falsely claiming local files cannot be accessed

Bug 3 (07:31 PM): "नायरा, मेरियां total किन्नियां social media दियां IDs आं"
- Must match Devanagari/Punjabi accounts query
- Must return the complete master accounts registry (2 Instagrams, Facebook + 2 pages, 3 YouTube channels,
  Fiverr, PromptBase, GitHub, Replit, 6 Gmails, etc.) instead of an old 2-line summary
"""

from __future__ import annotations

import os
from unittest.mock import patch, MagicMock

from app.files.deep_indexer import get_deep_indexer, extract_location_hint
from app.voice.speaker_verify import strip_wake_and_verify_prefix, get_speaker_gate
from app.knowledge.accounts import (
    format_full_master_accounts_summary_punjabi,
    format_single_platform_punjabi,
    get_connected_accounts_metadata,
    get_social_channels,
)
from app.ai.commands import COMMAND_REGISTRY, CommandContext
from app.ai.brain import NYRA_PERSONA
from app.ai.orchestrator import execute_command


def test_extract_location_hint():
    cleaned, loc = extract_location_hint("ਸਾਈਬਰ ਸਿੰਘ ਦੀ reference image desktop ਤੋਂ ਲੱਭੋ")
    assert loc == "desktop"
    assert "reference image" in cleaned

    cleaned_e, loc_e = extract_location_hint("ਮੇਰੇ PC ਦੇ E ਫੋਲਡਰ ਵਿੱਚ ਕਿਹੜੀਆਂ-ਕਿਹੜੀਆਂ ਫਾਈਲਾਂ ਪਈਆਂ ਵਾ")
    assert loc_e == "e"


def test_bug1_reference_image_desktop_routing():
    """Query 'ਸਾਈਬਰ ਸਿੰਘ ਦੀ reference image desktop ਤੋਂ ਲੱਭੋ' must NOT return bio.
    It must invoke file/image search prioritizing Desktop."""
    query = "ਸਾਈਬਰ ਸਿੰਘ ਦੀ reference image desktop ਤੋਂ ਲੱਭੋ"
    ctx = MagicMock(spec=CommandContext)

    matched_cmd = None
    matched_match = None
    for cmd in COMMAND_REGISTRY:
        m = cmd.pattern.search(query)
        if m:
            matched_cmd = cmd
            matched_match = m
            break

    assert matched_cmd is not None
    assert matched_cmd.name == "find_image"
    assert matched_cmd.name != "about_cyber_singh"

    with patch("os.startfile", return_value=None):
        resp = matched_cmd.handle(matched_match, ctx)

    assert "ਸਾਈਬਰ ਸਿੰਘ ਇੱਕ AI-ਸੰਚਾਲਿਤ" not in resp
    assert any(term in resp for term in ["ਮਿਲ ਗਈ", "ਖੋਲ੍ਹ ਦਿੱਤੀ", "ਲੱਭ", "ਫਾਈਲ", "image", "Desktop", "ਡੈਸਕਟਾਪ"])


def test_bug2_wake_verify_prefix_and_folder_listing():
    """Utterance with 'wake up and verify' prefix must unlock speaker gate and list folder files."""
    utterance = "Naira, wake up and verify my voice. ਨਾਇਰਾ, ਮੇਰੇ PC ਦੇ E ਫੋਲਡਰ ਵਿੱਚ ਕਿਹੜੀਆਂ-ਕਿਹੜੀਆਂ ਫਾਈਲਾਂ ਪਈਆਂ ਵਾ?"

    has_prefix, remainder = strip_wake_and_verify_prefix(utterance)
    assert has_prefix is True
    assert "E ਫੋਲਡਰ" in remainder

    # Test direct drive/folder listing via deep_indexer
    indexer = get_deep_indexer()
    success, reply, items = indexer.list_drive_or_folder_contents("e", max_items=10, open_folder=False)
    assert success is True
    assert "E" in reply and ("ਡਰਾਈਵ" in reply or "ਫੋਲਡਰ" in reply or "E:\\" in reply)
    assert len(items) > 0

    # Ensure NYRA_PERSONA explicitly declares local drive access
    assert "E:\\" in NYRA_PERSONA or "ਲੋਕਲ ਫਾਈਲਾਂ" in NYRA_PERSONA or "ਸਿੱਧੀ ਐਕਸੈਸ" in NYRA_PERSONA

    # Test command matching on remainder
    ctx = MagicMock(spec=CommandContext)
    matched_cmd = None
    matched_match = None
    for cmd in COMMAND_REGISTRY:
        m = cmd.pattern.search(remainder)
        if m:
            matched_cmd = cmd
            matched_match = m
            break

    assert matched_cmd is not None
    assert matched_cmd.name == "list_drive_or_folder_files"

    resp = matched_cmd.handle(matched_match, ctx)
    assert "ਮੈਂ ਫਿਲਹਾਲ ਤੁਹਾਡੇ PC ਦੀਆਂ ਲੋਕਲ ਫਾਈਲਾਂ ਨੂੰ ਸਿੱਧਾ ਐਕਸੈਸ ਨਹੀਂ ਕਰ ਸਕਦੀ" not in resp
    assert "E:\\" in resp or "ਫਾਈਲਾਂ" in resp or "ਫੋਲਡਰ" in resp


def test_bug2_orchestrator_wake_verify_integration():
    """Orchestrator execute_command with wake-and-verify prefix unlocks and runs trailing query."""
    gate = get_speaker_gate()
    gate._verified = False

    utterance = "Naira, wake up and verify my voice. ਨਾਇਰਾ, ਮੇਰੇ PC ਦੇ E ਫੋਲਡਰ ਵਿੱਚ ਕਿਹੜੀਆਂ-ਕਿਹੜੀਆਂ ਫਾਈਲਾਂ ਪਈਆਂ ਵਾ?"
    res = execute_command(utterance)

    # Gate must now be unlocked
    assert gate.is_verified() is True
    reply = res.response
    # Reply must contain files from E:\, NOT the cannot-access error
    assert "ਮੈਂ ਫਿਲਹਾਲ ਤੁਹਾਡੇ PC ਦੀਆਂ ਲੋਕਲ ਫਾਈਲਾਂ ਨੂੰ ਸਿੱਧਾ ਐਕਸੈਸ ਨਹੀਂ ਕਰ ਸਕਦੀ" not in reply
    assert "E:\\" in reply or "ਫਾਈਲਾਂ" in reply or "ਫੋਲਡਰ" in reply


def test_bug3_devanagari_total_social_media_ids():
    """Query 'नायरा, मेरियां total किन्नियां social media दियां IDs आं' must return full master registry."""
    query = "नायरा, मेरियां total किन्नियां social media दियां IDs आं"
    ctx = MagicMock(spec=CommandContext)

    matched_cmd = None
    matched_match = None
    for cmd in COMMAND_REGISTRY:
        m = cmd.pattern.search(query)
        if m:
            matched_cmd = cmd
            matched_match = m
            break

    assert matched_cmd is not None
    assert matched_cmd.name in ("user_social_media", "notebook_accounts")

    resp = matched_cmd.handle(matched_match, ctx)
    # Must contain full counts
    assert "27+" in resp or "27 ਤੋਂ ਵੱਧ" in resp or "Instagram" in resp
    assert "Instagram (ਇੰਸਟਾਗ੍ਰਾਮ, 2 Accounts)" in resp
    assert "@cyber_singh.official" in resp
    assert "@canva_by_mr.writer" in resp
    assert "Facebook (ਫੇਸਬੁੱਕ)" in resp
    assert "YouTube (ਯੂਟਿਊਬ, 3 Channels)" in resp
    assert "Param World AI" in resp
    assert "Fiverr" in resp
    assert "PromptBase" in resp
    assert "Replit (3 Accounts)" in resp
    assert "manjots357@gmail.com" in resp
    assert "cybersinghai0506@gmail.com" in resp
    assert "cybersingh.in" in resp


def test_bug3_single_platform_queries():
    """Single platform queries (Instagram, Facebook, YouTube, PromptBase) return targeted rich info."""
    ig_reply = format_single_platform_punjabi("Instagram ਦੇ ਕਿਹੜੇ accounts ਹਨ?")
    assert ig_reply is not None
    assert "@cyber_singh.official" in ig_reply
    assert "@canva_by_mr.writer" in ig_reply

    fb_reply = format_single_platform_punjabi("Facebook ਤੇ ਕਿੰਨੇ pages ਹਨ?")
    assert fb_reply is not None
    assert "Facebook Pages" in fb_reply or "ਅਧਿਕਾਰਤ Pages" in fb_reply

    yt_reply = format_single_platform_punjabi("YouTube ਦੇ ਕਿੰਨੇ channels ਹਨ?")
    assert yt_reply is not None
    assert "Param World AI" in yt_reply
    assert "Daily Smart Tips" in yt_reply
