"""google-genai SDK path of GeminiProvider (mocked: no network)."""
import time
from types import SimpleNamespace

import app.ai.providers as providers


class _Err(Exception):
    def __init__(self, code):
        super().__init__(f"{code} error")
        self.code = code


def _fake_client(behaviour):
    calls = []

    def generate_content(model, contents, config):
        calls.append(model)
        out = behaviour(model)
        if isinstance(out, Exception):
            raise out
        return SimpleNamespace(text=out, usage_metadata=SimpleNamespace(
            prompt_token_count=1, candidates_token_count=2, total_token_count=3))

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    return client, calls


def _setup(monkeypatch, behaviour):
    client, calls = _fake_client(behaviour)
    monkeypatch.setattr(providers, "GEMINI_USE_SDK", True)
    monkeypatch.setattr(providers, "_genai_client", lambda key: client)
    providers._gemini_cooldown.clear()
    return calls


def test_sdk_success(monkeypatch):
    calls = _setup(monkeypatch, lambda m: "sat sri akal")
    r = providers.GeminiProvider(api_key="k", model="gemini-2.5-flash").generate("hi")
    assert r.ok and r.message == "sat sri akal" and calls == ["gemini-2.5-flash"]


def test_sdk_falls_back_and_cools_down_dead_model(monkeypatch):
    calls = _setup(monkeypatch, lambda m: _Err(404) if m != "gemini-3.1-flash-lite" else "ok")
    p = providers.GeminiProvider(api_key="k", model="gemini-2.5-flash")
    assert p.generate("hi").message == "ok"
    calls.clear()
    assert p.generate("again").message == "ok"
    assert calls == ["gemini-3.1-flash-lite"]  # 404 models skipped on the next turn


def test_sdk_bad_key_does_not_walk_the_chain(monkeypatch):
    calls = _setup(monkeypatch, lambda m: _Err(400))
    r = providers.GeminiProvider(api_key="k", model="gemini-2.5-flash").generate("hi")
    assert not r.ok and len(calls) == 1
