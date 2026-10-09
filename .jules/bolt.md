## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.

## 2024-10-08 - Synchronous TCP connections blocking FastAPI main thread
**Learning:** `socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect(("1.1.1.1", 53))` performs a synchronous TCP handshake. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this blocks the main thread for 10-20ms per check, introducing a massive bottleneck and adding up to significant lag over multiple rapid requests.
**Action:** Implement a short TTL cache (e.g., 10 seconds) for network connectivity checks to prevent doing a TCP handshake on every single poll. Ensure a small timeout is set to limit blocking time on a cache miss.
