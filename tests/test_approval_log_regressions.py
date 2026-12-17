"""Offline regression checks for approval ownership and credential output."""
import io
import time

from app.core.config import settings
from app.security.confirmation import ConfirmationStore, PendingConfirmation
from main import _print_banner


def entry():
    return PendingConfirmation(command=object(), match=None, context=None, transcript="synthetic")


def test_consumed_approval_is_single_use():
    store = ConfirmationStore()
    request = entry()
    store.set(request)
    assert store.consume(expected_id=request.id) is request
    assert store.consume(expected_id=request.id) is None


def test_replaced_approval_is_not_consumed_by_stale_decision():
    store = ConfirmationStore()
    first, second = entry(), entry()
    store.set(first)
    store.set(second)
    assert store.consume(expected_id=first.id) is None
    assert store.get() is second


def test_expired_approval_cannot_be_consumed():
    store = ConfirmationStore()
    request = entry()
    request.created_at = time.monotonic() - 1000
    store.set(request)
    assert store.consume(expected_id=request.id) is None
    assert store.get() is None


def test_redirected_startup_banner_does_not_print_dashboard_credential(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr("sys.stdout", stream)
    _print_banner()
    assert settings.dashboard_token not in stream.getvalue()
    assert "CYBER_DASHBOARD_TOKEN" in stream.getvalue()
