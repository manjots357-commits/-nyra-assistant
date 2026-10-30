## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.

## 2026-10-10 - Asynchronous HTTP Request Optimization in FastAPI
**Learning:** I encountered an issue where synchronous HTTP requests using `urllib.request.urlopen` in a FastAPI `async def` route blocked the main asyncio event loop.
**Action:** When working in FastAPI async routes, use `asyncio.to_thread` for synchronous calls or switch to an async HTTP client (like `aiohttp` or `httpx`). Also, never permanently comment out essential platform-specific dependencies like `pywin32` during testing, ensure testing artifacts are deleted, and only merge intended optimizations.

## 2024-10-11 - Blocking Event Loop with Synchronous Operations in Polling Endpoints
**Learning:** The `/api/status` endpoint in FastAPI was directly calling `_status_payload()`, which performs synchronous operations (e.g., getting system status). Since this endpoint is frequently polled, running synchronous code in an `async def` function blocks the asyncio event loop, causing severe bottlenecks and performance degradation across the entire server.
**Action:** When a FastAPI `async def` endpoint needs to call a synchronous function that does non-trivial work (especially if called often), wrap it with `await asyncio.to_thread()` to offload the work and keep the event loop free.
