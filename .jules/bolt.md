## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.

## 2026-10-10 - Asynchronous HTTP Request Optimization in FastAPI
**Learning:** I encountered an issue where synchronous HTTP requests using `urllib.request.urlopen` in a FastAPI `async def` route blocked the main asyncio event loop.
**Action:** When working in FastAPI async routes, use `asyncio.to_thread` for synchronous calls or switch to an async HTTP client (like `aiohttp` or `httpx`). Also, never permanently comment out essential platform-specific dependencies like `pywin32` during testing, ensure testing artifacts are deleted, and only merge intended optimizations.

## 2024-10-13 - Synchronous Socket Connections in Network Checks
**Learning:** Checking network connectivity with a blocking socket (`socket.socket(...).connect(...)`) in `get_system_status` inside an async FastAPI route (`/api/status`) causes significant delays on the main event loop, taking anywhere from 10ms to >1 second (if it times out) on every frequent poll from the dashboard HUD.
**Action:** Always wrap frequent, synchronous OS/network checks (like connectivity tests or sensor polling) with a TTL-based cache using `time.monotonic()` to return instantaneous results for dashboard polling.
