import pytest
from app.voice.tts import EdgeTTS, _is_punjabi

def test_is_punjabi_detection():
    assert _is_punjabi("haanji, ki haal hai?") is True
    assert _is_punjabi("mainu samjh nai aa rahi") is True
    assert _is_punjabi("Hello, how are you?") is False
    assert _is_punjabi("The quick brown fox jumps over the lazy dog.") is False

def test_punjabi_voice_selection_overrides_to_en_in(monkeypatch):
    """Verify Punjabi text forces en-IN voice while English leaves it untouched."""
    tts = EdgeTTS(voice="en-US-JennyNeural", gender="female")

    # We monkeypatch edge_tts to intercept the communicate call.
    communicate_args = {}
    class FakeCommunicate:
        def __init__(self, text, voice, **kwargs):
            communicate_args["voice"] = voice
        async def save(self, path):
            with open(path, "w") as f:
                f.write("fake audio data")

    import edge_tts
    monkeypatch.setattr(edge_tts, "Communicate", FakeCommunicate)

    import os
    try:
        # Punjabi text
        tts.synthesize_to_file("haanji, mainu gal samjh aa gayi", "fake.mp3")
        assert communicate_args["voice"] == "en-IN-NeerjaNeural"

        # English text
        tts.synthesize_to_file("Hello there, this is English.", "fake.mp3")
        assert communicate_args["voice"] == "en-US-JennyNeural"
    finally:
        if os.path.exists("fake.mp3"):
            os.remove("fake.mp3")
