#!/usr/bin/env python3

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.voice.wakeword import _normalize, _parse_phrases
from app.core.config import settings
from app.voice.wakeword import VARIANT_PHRASES

def debug_extract_trailing_text():
    """Debug the trailing text extraction logic."""

    # Test case matching actual wake phrases
    wake_phrase = "cyber"  # This is what's in WAKE_PHRASE
    full_transcript = "cyber open chrome"

    print(f"Input: wake_phrase='{wake_phrase}', full_transcript='{full_transcript}'")

    # Normalize
    norm_full = _normalize(full_transcript)
    norm_phrase = _normalize(wake_phrase)
    print(f"Normalized: norm_full='{norm_full}', norm_phrase='{norm_phrase}'")

    # Get wake phrases from settings
    wake_phrases = [_normalize(p) for p in _parse_phrases(settings.wake_phrase)]
    variant_phrases = [_normalize(p) for p in VARIANT_PHRASES]
    print(f"Wake phrases from settings: {wake_phrases}")
    print(f"Variant phrases: {variant_phrases}")

    all_valid_starts = wake_phrases + variant_phrases
    print(f"All valid starts to check: {all_valid_starts}")

    # Extract trailing text after wake word
    trailing_text = None
    if norm_full:
        print("Checking each phrase...")
        # Check for each wake phrase and variant
        for phrase in all_valid_starts:
            print(f"  Checking phrase: '{phrase}'")
            if norm_full.startswith(phrase):
                print(f"    STARTS WITH! norm_full.startswith('{phrase}') is True")
                # Get text after the wake phrase
                remaining = norm_full[len(phrase):].strip()
                print(f"    Remaining after phrase: '{remaining}'")
                if remaining:
                    trailing_text = remaining
                    print(f"    Setting trailing_text to: '{trailing_text}'")
                else:
                    print(f"    Remaining is empty, trailing_text remains None")
                break
            else:
                print(f"    Does NOT start with '{phrase}'")
            # Also check for squashed version (for word-merging variants)
            squashed_norm = norm_full.replace(" ", "")
            squashed_phrase = phrase.replace(" ", "")
            print(f"    Squashed check: '{squashed_norm}' starts with '{squashed_phrase}'? {squashed_norm.startswith(squashed_phrase)}")
            if squashed_norm.startswith(squashed_phrase):
                print(f"    Squashed STARTS WITH!")
                # Get text after the wake phrase (need to map back to original spacing)
                # For simplicity, we'll use the remaining length from squashed version
                remaining_squashed = squashed_norm[len(squashed_phrase):]
                print(f"    Remaining squashed: '{remaining_squashed}'")
                if remaining_squashed:
                    # Approximate by taking the end of the original transcript
                    trailing_text = norm_full[len(phrase):].strip()
                    print(f"    Setting trailing_text from squashed match: '{trailing_text}'")
                break

    print(f"Result: trailing_text = '{trailing_text}'")

    # Also test with "hey cyber" prefix that Whisper might add
    print("\n" + "="*50)
    print("Testing with potential Whisper prefix...")
    wake_phrase = "cyber"
    full_transcript = "hey cyber open chrome"  # What Whisper might actually hear

    print(f"Input: wake_phrase='{wake_phrase}', full_transcript='{full_transcript}'")

    # Normalize
    norm_full = _normalize(full_transcript)
    norm_phrase = _normalize(wake_phrase)
    print(f"Normalized: norm_full='{norm_full}', norm_phrase='{norm_phrase}'")

    # Extract trailing text after wake word
    trailing_text = None
    if norm_full:
        print("Checking each phrase...")
        # Check for each wake phrase and variant
        for phrase in all_valid_starts:
            print(f"  Checking phrase: '{phrase}'")
            if norm_full.startswith(phrase):
                print(f"    STARTS WITH! norm_full.startswith('{phrase}') is True")
                # Get text after the wake phrase
                remaining = norm_full[len(phrase):].strip()
                print(f"    Remaining after phrase: '{remaining}'")
                if remaining:
                    trailing_text = remaining
                    print(f"    Setting trailing_text to: '{trailing_text}'")
                else:
                    print(f"    Remaining is empty, trailing_text remains None")
                break
            else:
                print(f"    Does NOT start with '{phrase}'")
            # Also check for squashed version (for word-merging variants)
            squashed_norm = norm_full.replace(" ", "")
            squashed_phrase = phrase.replace(" ", "")
            print(f"    Squashed check: '{squashed_norm}' starts with '{squashed_phrase}'? {squashed_norm.startswith(squashed_phrase)}")
            if squashed_norm.startswith(squashed_phrase):
                print(f"    Squashed STARTS WITH!")
                # Get text after the wake phrase (need to map back to original spacing)
                # For simplicity, we'll use the remaining length from squashed version
                remaining_squashed = squashed_norm[len(squashed_phrase):]
                print(f"    Remaining squashed: '{remaining_squashed}'")
                if remaining_squashed:
                    # Approximate by taking the end of the original transcript
                    trailing_text = norm_full[len(phrase):].strip()
                    print(f"    Setting trailing_text from squashed match: '{trailing_text}'")
                break

    print(f"Result: trailing_text = '{trailing_text}'")

if __name__ == "__main__":
    debug_extract_trailing_text()