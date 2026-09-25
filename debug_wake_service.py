#!/usr/bin/env python3

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.voice.wakeword import _normalize, _parse_phrases
from app.core.config import settings
from app.voice.wakeword import VARIANT_PHRASES

def test_wake_service_logic():
    """Test the actual wake service logic for extracting trailing text."""

    # Simulate what happens in wake_service.py
    wake_phrases = [_normalize(p) for p in _parse_phrases(settings.wake_phrase)]
    variant_phrases = [_normalize(p) for p in VARIANT_PHRASES]
    norm_transcript = _normalize("hey cyber open chrome")  # This is what we get from STT

    print(f"Wake phrases: {wake_phrases}")
    print(f"Variant phrases: {variant_phrases}")
    print(f"Normalized transcript: '{norm_transcript}'")

    # Extract trailing text after wake word
    trailing_text = None
    if norm_transcript:
        # Check for each wake phrase and variant to find where it appears in the transcript
        for phrase in wake_phrases + variant_phrases:
            # Find the phrase in the normalized transcript
            pos = norm_transcript.find(phrase)
            if pos != -1:
                print(f"Found '{phrase}' at position {pos}")
                # Get text after the wake phrase
                remaining = norm_transcript[pos + len(phrase):].strip()
                print(f"Remaining after phrase: '{remaining}'")
                if remaining:
                    trailing_text = remaining
                else:
                    trailing_text = ""  # Explicitly set to empty string
                break
            # Also check for squashed version (for word-merging variants)
            squashed_norm = norm_transcript.replace(" ", "")
            squashed_phrase = phrase.replace(" ", "")
            pos_squashed = squashed_norm.find(squashed_phrase)
            if pos_squashed != -1:
                print(f"Found squashed '{squashed_phrase}' at position {pos_squashed}")
                # Get text after the wake phrase in squashed version
                remaining_squashed = squashed_norm[pos_squashed + len(squashed_phrase):]
                if remaining_squashed:
                    # Approximate by taking from the original transcript
                    # We need to map the position back to the original spacing
                    # For simplicity, we'll extract from the original transcript
                    # starting approximately where the phrase was found
                    approx_pos = norm_transcript.find(phrase)
                    if approx_pos != -1:
                        remaining = norm_transcript[approx_pos + len(phrase):].strip()
                        if remaining:
                            trailing_text = remaining
                        else:
                            trailing_text = ""
                else:
                    trailing_text = ""
                break

    print(f"Result trailing_text: '{trailing_text}'")

    # Test the actual case from our test
    assert trailing_text == "open chrome", f"Expected 'open chrome', got '{trailing_text}'"
    print("TEST PASSED!")

if __name__ == "__main__":
    test_wake_service_logic()