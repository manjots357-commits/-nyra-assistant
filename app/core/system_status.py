"""
Read-only system status (Level 0 / SAFE tool). No side effects.
"""
from __future__ import annotations

import socket
import threading
import time

import psutil

# Cache variables for network status
_NETWORK_CACHE_TTL = 10.0
_network_cache_lock = threading.Lock()
_last_network_status = False
_last_network_check_time = 0.0


def get_system_status() -> dict:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    battery = None
    try:
        b = psutil.sensors_battery()
        if b is not None:
            battery = {
                "percent": b.percent,
                "plugged_in": b.power_plugged,
            }
    except Exception:
        battery = None

    net_connected = _check_network()

    active_window = "Unknown"
    try:
        from app.windows.launcher import get_active_window_title
        active_window = get_active_window_title()
    except Exception:
        pass

    return {
        # ⚡ Bolt Optimization: Using interval=None prevents a 200ms synchronous
        # block on the main thread during every status poll. It returns the
        # % since the last call instantly.
        "cpu_percent": psutil.cpu_percent(interval=None),
        "ram_percent": vm.percent,
        "ram_used_gb": round(vm.used / (1024 ** 3), 2),
        "ram_total_gb": round(vm.total / (1024 ** 3), 2),
        "disk_percent": disk.percent,
        "disk_used_gb": round(disk.used / (1024 ** 3), 2),
        "disk_total_gb": round(disk.total / (1024 ** 3), 2),
        "battery": battery,
        "network_connected": net_connected,
        "hostname": socket.gethostname(),
        "active_window": active_window,
    }


def _check_network(timeout: float = 1.0) -> bool:
    global _last_network_status, _last_network_check_time
    now = time.monotonic()

    # Fast path: check cache without lock
    if now - _last_network_check_time < _NETWORK_CACHE_TTL:
        return _last_network_status

    with _network_cache_lock:
        # Double-check inside lock
        if time.monotonic() - _last_network_check_time < _NETWORK_CACHE_TTL:
            return _last_network_status

        try:
            # Use context manager and instance timeout to avoid global state mutation
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                sock.connect(("1.1.1.1", 53))
            _last_network_status = True
        except Exception:
            _last_network_status = False

        _last_network_check_time = time.monotonic()
        return _last_network_status


def format_system_status_spoken(status: dict | None = None) -> str:
    """
    Formats read-only system status into a natural, spoken response.
    Never reveals private secrets, passwords, or tokens.
    """
    st = status if status is not None else get_system_status()
    cpu = st.get("cpu_percent", 0)
    ram = st.get("ram_percent", 0)
    disk = st.get("disk_percent", 0)
    bat = st.get("battery")
    bat_str = f"te battery {bat['percent']} percent hai" if bat else ""
    active_win = st.get("active_window", "")
    win_str = f"Current window: {active_win}." if active_win and active_win != "Unknown" else ""

    parts = [f"System status: CPU {cpu} percent, memory {ram} percent, disk {disk} percent used."]
    if bat_str:
        parts.append(bat_str + ".")
    if win_str:
        parts.append(win_str)
    return " ".join(parts)

