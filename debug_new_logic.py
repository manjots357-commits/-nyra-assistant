#!/usr/bin/env python3

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.voice.wakeword import _normalize, _parse_phrases
from app.core.config import settings
from app.voice.wakeword import VARIANT_PHRASES

def debug_new_extract_logic():
    """Debug the new trailing text extraction logic."""

    # Test cases
    test_cases = [
        ("hey cyber", "hey cyber open chrome", "open chrome"),
        ("hey cyber", "hey cyber.", ""),
        ("hey cyber", "hey cyber", ""),
        ("cyber", "cyber open chrome", "open chrome"),
        ("nyra", "nyra open chrome", "open chrome"),
        ("hey cyber", "hey cyber,   open   chrome", "open   chrome"),
    ]

    # Get wake phrases from settings
    wake_phrases = [_normalize(p) for p in _parse_phrases(settings.wake_phrase)]
    variant_phrases = [_normalize(p) for p in VARIANT_PHRASES]
    print("Wake phrases from settings:", wake_phrases)
    print("Variant phrases:", variant_phrases)

    all_valid_starts = wake_phrases + variant_phrases
    print("All valid starts to check:", all_valid_starts)

    for wake_phrase, full_transcript, expected in test_cases:
        print("\nTesting: '{wake_phrase}' + '{full_transcript}'".format(
            wake_phrase=wake_phrase, full_transcript=full_transcript))

        # Normalize
        norm_full = _normalize(full_transcript)
        norm_phrase = _normalize(wake_phrase)
        print("  Normalized: '{norm_full}' vs '{norm_phrase}'".format(
            norm_full=norm_full, norm_phrase=norm_phrase))

        # Extract trailing text after wake word using new logic
        trailing_text = None
        if norm_full:
            # Check for each wake phrase and variant to find where it appears in the transcript
            for phrase in all_valid_starts:
                # Find the phrase in the normalized transcript
                pos = norm_full.find(phrase)
                if pos != -1:
                    print("    Found '{phrase}' at position {pos}".format(
                        phrase=phrase, pos=pos))
                    # Get text after the wake phrase
                    remaining = norm_full[pos + len(phrase):].strip()
                    print("    Remaining after phrase: '{remaining}'".format(
                        remaining=remaining))
                    if remaining:
                        trailing_text = remaining
                    else:
                        trailing_text = ""  # Explicitly set to empty string
                    break
                # Also check for squashed version (for word-merging variants)
                squashed_norm = norm_full.replace(" ", "")
                squashed_phrase = phrase.replace(" ", "")
                pos_squashed = squashed_norm.find(squashed_phrase)
                if pos_squashed != -1:
                    print("    Found squashed '{squashed_phrase}' at position {pos_squashed}".format(
                        squashed_phrase=squashed_phrase, pos_squashed=pos_squashed))
                    # Get text after the wake phrase in squashed version
                    remaining_squashed = squashed_norm[pos_squashed + len(squashed_phrase):]
                    if remaining_squashed:
                        # Approximate by taking from the original transcript
                        # We need to map the position back to the original spacing
                        # For simplicity, we'll extract from the original transcript
                        # starting approximately where the phrase was found
                        approx_pos = norm_full.find(phrase)
                        if approx_pos != -1:
                            remaining = norm_full[approx_pos + len(phrase):].strip()
                            if remaining:
                                trailing_text = remaining
                            else:
                                trailing_text = ""
                    else:
                        trailing_text = ""
                    break

        actual = trailing_text if trailing_text is not None else ""
        expected = expected if expected is not None else ""

        if actual == expected:
            print("  PASS: expected '{}', got '{}'".format(expected, actual))
        else:
            print("  FAIL: expected '{}', got '{}'".format(expected, actual))

if __name__ == "__main__":
    debug_new_extract_logic()