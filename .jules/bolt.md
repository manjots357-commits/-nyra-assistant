## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.
## 2024-10-10 - Synchronous _check_network blocking FastAPI main thread
**Learning:** `_check_network` in `app/core/system_status.py` opens a socket connection to 1.1.1.1 on port 53 synchronously. Because `get_system_status()` is called frequently by the main thread during FastAPI's `/api/status` endpoint polling, this caused severe latency and bottlenecking.
**Action:** Implemented a TTL cache (`_NETWORK_CACHE`) in `_check_network` to cache the network connectivity result for 10 seconds, drastically reducing the polling overhead from ~1 second to ~0.0001 seconds.
