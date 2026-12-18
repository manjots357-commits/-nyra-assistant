## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.

## 2026-10-10 - Asynchronous HTTP Request Optimization in FastAPI
**Learning:** I encountered an issue where synchronous HTTP requests using `urllib.request.urlopen` in a FastAPI `async def` route blocked the main asyncio event loop.
**Action:** When working in FastAPI async routes, use `asyncio.to_thread` for synchronous calls or switch to an async HTTP client (like `aiohttp` or `httpx`). Also, never permanently comment out essential platform-specific dependencies like `pywin32` during testing, ensure testing artifacts are deleted, and only merge intended optimizations.
## 2024-10-10 - Asynchronous Execution of Synchronous Operations
**Learning:** `_status_payload` contained synchronous blocking calls like `get_system_status()` (which queries `psutil` and checks network via `socket`). Executing it directly inside an `async def` FastAPI route blocked the main asyncio event loop, causing severe latency during frequent polling.
**Action:** Use `await asyncio.to_thread(_status_payload)` to offload these blocking synchronous operations to a background thread, preventing the FastAPI main thread from hanging during frequent status polling. Ensure testing artifacts and environment-specific dependency removals are reverted before merging.
