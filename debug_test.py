#!/usr/bin/env python3

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.voice.wakeword import _normalize
from app.core.config import settings
from app.voice.wakeword import _parse_phrases
from app.voice.wakeword import VARIANT_PHRASES

def debug_test():
    """Debug the exact test case that's failing."""

    # Exact test case from test_continuous_speech_simple.py
    wake_phrase = "hey cyber"
    full_transcript = "hey cyber open chrome"
    expected = "open chrome"

    print(f"Testing: wake_phrase='{wake_phrase}', full_transcript='{full_transcript}', expected='{expected}'")

    # Get the actual wake phrases from settings
    wake_phrases = [_normalize(p) for p in _parse_phrases(settings.wake_phrase)]
    variant_phrases = [_normalize(p) for p in VARIANT_PHRASES]
    all_valid_starts = wake_phrases + variant_phrases

    print(f"Wake phrases from settings: {wake_phrases}")
    print(f"Variant phrases: {variant_phrases}")
    print(f"All valid starts: {all_valid_starts}")

    norm_full = _normalize(full_transcript)
    norm_phrase = _normalize(wake_phrase)

    print(f"Normalized full: '{norm_full}'")
    print(f"Normalized phrase: '{norm_phrase}'")

    # Check if it starts with any valid wake phrase/variant (OLD TEST LOGIC)
    found_match = False
    trailing = None

    for phrase in all_valid_starts:
        print(f"  Checking if '{norm_full}' starts with '{phrase}': {norm_full.startswith(phrase)}")
        if norm_full.startswith(phrase):
            found_match = True
            # Extract trailing text
            remaining = norm_full[len(phrase):].strip()
            print(f"    Remaining after stripping: '{remaining}'")
            trailing = remaining if remaining else None
            print(f"    Trailing set to: {trailing}")
            break
        # Check squashed version for word-merging variants
        squashed_norm = norm_full.replace(" ", "")
        squashed_phrase = phrase.replace(" ", "")
        print(f"    Squashed: '{squashed_norm}' starts with '{squashed_phrase}': {squashed_norm.startswith(squashed_phrase)}")
        if squashed_norm.startswith(squashed_phrase):
            found_match = True
            # For squashed match, we approximate by taking from original
            remaining = norm_full[len(phrase):].strip()
            print(f"    Squashed match remaining: '{remaining}'")
            trailing = remaining if remaining else None
            print(f"    Trailing set to: {trailing}")
            break

    print(f"Found match (OLD LOGIC): {found_match}")
    print(f"Trailing (OLD LOGIC): {trailing}")

    actual = trailing if trailing is not None else ""
    print(f"Actual (OLD LOGIC): '{actual}'")
    print(f"Expected: '{expected}'")
    print(f"Match: {actual == expected}")

    print("\n" + "="*50)
    print("NEW LOGIC (what's actually implemented):")

    # NEW LOGIC - find phrase anywhere in transcript
    norm_transcript = norm_full  # This is what we have after normalization
    trailing_text = None
    if norm_transcript:
        # Check for each wake phrase and variant to find where it appears in the transcript
        for phrase in all_valid_starts:
            # Find the phrase in the normalized transcript
            pos = norm_transcript.find(phrase)
            if pos != -1:
                print(f"  Found '{phrase}' at position {pos}")
                # Get text after the wake phrase
                remaining = norm_transcript[pos + len(phrase):].strip()
                print(f"    Remaining after phrase: '{remaining}'")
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
                print(f"  Found squashed '{squashed_phrase}' at position {pos_squashed}")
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

    print(f"Trailing (NEW LOGIC): '{trailing_text}'")
    actual_new = trailing_text if trailing_text is not None else ""
    print(f"Actual (NEW LOGIC): '{actual_new}'")
    print(f"Match: {actual_new == expected}")

if __name__ == "__main__":
    debug_test()