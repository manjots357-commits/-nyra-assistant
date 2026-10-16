import socket
import threading
import time
from unittest import mock

import pytest

from app.core import system_status

# Save original cache variables to restore them after each test
@pytest.fixture(autouse=True)
def reset_network_cache():
    original_status = system_status._last_network_status
    original_time = system_status._last_network_check_time
    # -inf ensures it is definitely older than the TTL
    system_status._last_network_check_time = float('-inf')
    system_status._last_network_status = False
    yield
    system_status._last_network_status = original_status
    system_status._last_network_check_time = original_time

def test_check_network_cache_hit():
    """Test that a recent successful network check is cached."""
    with mock.patch("socket.socket") as mock_socket:
        mock_sock_instance = mock.MagicMock()
        mock_socket.return_value.__enter__.return_value = mock_sock_instance

        # First call should hit the network
        res1 = system_status._check_network()
        assert res1 is True
        assert mock_socket.call_count == 1

        # Second call immediately after should return cached value
        res2 = system_status._check_network()
        assert res2 is True
        # Socket should NOT have been called again
        assert mock_socket.call_count == 1

def test_check_network_cache_expiry():
    """Test that the cache expires after the TTL."""
    with mock.patch("socket.socket") as mock_socket:
        mock_sock_instance = mock.MagicMock()
        mock_socket.return_value.__enter__.return_value = mock_sock_instance

        with mock.patch("time.monotonic") as mock_time:
            mock_time.return_value = 100.0

            # Initial call
            res1 = system_status._check_network()
            assert res1 is True
            assert mock_socket.call_count == 1

            # Advance time past TTL
            mock_time.return_value = 100.0 + system_status._NETWORK_CACHE_TTL + 0.1

            # This call should hit the network again
            res2 = system_status._check_network()
            assert res2 is True
            assert mock_socket.call_count == 2

def test_check_network_offline_failure():
    """Test when the network is unreachable."""
    with mock.patch("socket.socket") as mock_socket:
        mock_sock_instance = mock.MagicMock()
        mock_socket.return_value.__enter__.return_value = mock_sock_instance

        # Simulate connection failure
        mock_sock_instance.connect.side_effect = socket.timeout("Timed out")

        res = system_status._check_network()
        assert res is False

        # It should cache the failure
        res2 = system_status._check_network()
        assert res2 is False
        assert mock_socket.call_count == 1

def test_check_network_socket_cleanup():
    """Test that the socket is properly closed."""
    with mock.patch("socket.socket") as mock_socket:
        mock_sock_instance = mock.MagicMock()
        mock_socket.return_value.__enter__.return_value = mock_sock_instance

        system_status._check_network()

        # Because we used a context manager (`with socket.socket(...) as sock:`),
        # __exit__ should have been called, which closes the socket.
        mock_socket.return_value.__exit__.assert_called_once()

def test_global_timeout_preservation():
    """Test that global socket timeout is not modified."""
    original_timeout = socket.getdefaulttimeout()
    try:
        # Set to a known value
        socket.setdefaulttimeout(42.0)

        # We need to test the real socket logic, or mock it to ensure it does not call setdefaulttimeout
        with mock.patch("socket.setdefaulttimeout") as mock_set:
            with mock.patch("socket.socket") as mock_socket:
                mock_sock_instance = mock.MagicMock()
                mock_socket.return_value.__enter__.return_value = mock_sock_instance

                system_status._check_network(timeout=5.0)

                # setdefaulttimeout should NOT be called
                mock_set.assert_not_called()

                # The instance method should be called
                mock_sock_instance.settimeout.assert_called_once_with(5.0)

        # Global timeout should remain unchanged
        assert socket.getdefaulttimeout() == 42.0
    finally:
        socket.setdefaulttimeout(original_timeout)

def test_check_network_concurrent_calls():
    """Test concurrent thread safety using the lock."""
    call_count = 0
    lock = threading.Lock()

    # We want to mock socket.socket so it pauses, allowing multiple threads to hit the block
    def mock_socket_init(*args, **kwargs):
        nonlocal call_count
        with lock:
            call_count += 1
        time.sleep(0.1) # Simulate slow network
        mock_instance = mock.MagicMock()
        mock_context = mock.MagicMock()
        mock_context.__enter__.return_value = mock_instance
        return mock_context

    with mock.patch("socket.socket", side_effect=mock_socket_init):
        threads = []
        results = []

        def worker():
            res = system_status._check_network()
            results.append(res)

        for _ in range(5):
            t = threading.Thread(target=worker)
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        # Due to caching and double-checked locking, the socket should only be initialized once
        assert call_count == 1
        # All threads should get True (default mock behavior since we don't throw)
        assert all(results)
