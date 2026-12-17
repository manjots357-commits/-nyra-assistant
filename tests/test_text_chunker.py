"""
Unit tests for app.core.text_chunker.
"""

import pytest
from app.core.text_chunker import TextChunk, TextChunker, chunk_text_for_speech


def test_empty_and_whitespace_input():
    assert chunk_text_for_speech("") == []
    assert chunk_text_for_speech("   \n\t  ") == []
    assert chunk_text_for_speech(None) == []


def test_single_short_sentence():
    chunks = chunk_text_for_speech("Hello, I am Cyber.")
    assert len(chunks) == 1
    assert chunks[0].text == "Hello, I am Cyber."
    assert chunks[0].is_first is True
    assert chunks[0].is_final is True
    assert chunks[0].index == 0
    assert chunks[0].pause_duration == 0.35


def test_sentence_boundaries_split():
    text = "First sentence here. Second sentence starts now! And what about the third?"
    chunks = chunk_text_for_speech(text)
    assert len(chunks) == 3
    assert chunks[0].text == "First sentence here."
    assert chunks[0].is_first is True
    assert chunks[0].is_final is False
    assert chunks[1].text == "Second sentence starts now!"
    assert chunks[2].text == "And what about the third?"
    assert chunks[2].is_final is True


def test_punjabi_danda_sentence_boundary():
    text = "Main theek haan। Tussi kive ho?"
    chunks = chunk_text_for_speech(text)
    assert len(chunks) == 2
    assert "Main theek haan।" in chunks[0].text
    assert "Tussi kive ho?" in chunks[1].text


def test_short_first_chunk_optimization():
    # Long first sentence with commas
    text = (
        "Sure, I can help you with that task right away, and then we will examine "
        "all the files together in DaVinci Resolve."
    )
    chunker = TextChunker(first_chunk_max_chars=50, max_chunk_chars=120)
    chunks = chunker.chunk_text(text)

    # First chunk must be <= 50 chars (plus small split margin if comma is around boundary)
    assert len(chunks) >= 2
    assert chunks[0].is_first is True
    assert len(chunks[0].text) <= 55
    # First chunk breaks at the comma
    assert chunks[0].text.endswith(",") or chunks[0].pause_duration == 0.15


def test_abbreviation_and_decimal_protection():
    text = "Dr. Smith bought 3.14 meters of cable for $19.99 at 4:30 p.m. from amazon.com."
    chunker = TextChunker(first_chunk_max_chars=100)
    chunks = chunker.chunk_text(text)
    # Shouldn't split on Dr., 3.14, $19.99, 4:30, p.m., or amazon.com
    assert len(chunks) == 1
    assert "Dr. Smith" in chunks[0].text
    assert "3.14" in chunks[0].text
    assert "$19.99" in chunks[0].text
    assert "4:30" in chunks[0].text
    assert "amazon.com" in chunks[0].text


def test_url_protection():
    text = "Visit https://youtube.com for info. It is helpful."
    chunks = chunk_text_for_speech(text)
    assert len(chunks) == 2
    assert "https://youtube.com" in chunks[0].text
    assert chunks[1].text == "It is helpful."


def test_paragraph_breaks_and_pauses():
    text = "Paragraph one content.\n\nParagraph two content."
    chunks = chunk_text_for_speech(text)
    assert len(chunks) == 2
    assert chunks[0].text == "Paragraph one content."
    # Paragraph break should yield a longer pause (>= 0.4s)
    assert chunks[0].pause_duration >= 0.40
    assert chunks[1].text == "Paragraph two content."


def test_clause_boundary_pauses():
    chunker = TextChunker(first_chunk_max_chars=40, max_chunk_chars=50)
    chunks = chunker.chunk_text("First clause here; second clause follows, third is last.")
    assert len(chunks) >= 2
    # Chunk ending in semicolon or comma has ~0.15s pause
    if chunks[0].text.endswith(";") or chunks[0].text.endswith(","):
        assert chunks[0].pause_duration == 0.15


def test_index_and_flags_consistency():
    text = "One. Two. Three. Four."
    chunks = chunk_text_for_speech(text)
    assert len(chunks) == 4
    for i, c in enumerate(chunks):
        assert c.index == i
        assert c.is_first == (i == 0)
        assert c.is_final == (i == 3)
