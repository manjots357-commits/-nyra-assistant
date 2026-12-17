"""
Simple test for continuous speech capture logic.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.voice.wake_service import extract_trailing_text


def test_extract_trailing_text():
    """Test the logic for extracting trailing text after wake word."""

    # Test cases: (wake_phrase, full_transcript, expected_trailing_text)
    test_cases = [
        # Basic cases - ONLY actual wake phrases should trigger extraction
        ("hey cyber", "hey cyber open chrome", "open chrome"),
        ("hey cyber", "hey cyber.", ""),
        ("hey cyber", "hey cyber", ""),

        # With punctuation
        ("hey cyber", "hey cyber, open chrome", "open chrome"),
        ("hey cyber", "hey cyber! open chrome", "open chrome"),

        # Different wake phrases
        ("hey cyber", "hey cyber open chrome", "open chrome"),
        ("cyber", "cyber open chrome", "open chrome"),
        ("cyber", "cyber open chrome", "open chrome"),

        # Variants (these should NOT be treated as wake phrases for extraction)
        ("saiber", "saiber open chrome", ""),
        ("myra", "myra open chrome", ""),

        # Extra spaces
        ("hey cyber", "hey cyber   open   chrome", "open   chrome"),
        ("hey cyber", "  hey cyber open chrome  ", "open chrome"),

        # Case insensitive
        ("HEY CYBER", "Hey Cyber Open Chrome", "Open Chrome"),
        ("Hey Cyber", "hey cyber open chrome", "open chrome"),
    ]

    for wake_phrase, full_transcript, expected in test_cases:
        actual = extract_trailing_text(full_transcript) or ""
        assert actual == expected, f"For '{wake_phrase}' + '{full_transcript}': expected '{expected}', got '{actual}'"
        print(f"✓ '{wake_phrase}' + '{full_transcript}' -> '{actual}'")


if __name__ == "__main__":
    test_extract_trailing_text()
    print("All trailing text extraction tests passed!")