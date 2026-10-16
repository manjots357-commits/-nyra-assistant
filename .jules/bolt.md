## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.

## 2026-10-10 - Asynchronous HTTP Request Optimization in FastAPI
**Learning:** I encountered an issue where synchronous HTTP requests using `urllib.request.urlopen` in a FastAPI `async def` route blocked the main asyncio event loop.
**Action:** When working in FastAPI async routes, use `asyncio.to_thread` for synchronous calls or switch to an async HTTP client (like `aiohttp` or `httpx`). Also, never permanently comment out essential platform-specific dependencies like `pywin32` during testing, ensure testing artifacts are deleted, and only merge intended optimizations.

## 2026-10-16 - Network Check Blocking FastAPI Event Loop
**Learning:** The `_check_network()` function performs a synchronous socket connection test. When called by frequently polled endpoints like `/api/status`, this blocks the main thread (up to 1s timeout if offline), degrading the entire application's performance.
**Action:** Applied TTL caching to synchronous operations that don't need real-time precision but are polled frequently. A 10-second cache guarantees the app stays responsive even when offline.
