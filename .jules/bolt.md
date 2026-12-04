## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.

## 2026-10-10 - Asynchronous HTTP Request Optimization in FastAPI
**Learning:** I encountered an issue where synchronous HTTP requests using `urllib.request.urlopen` in a FastAPI `async def` route blocked the main asyncio event loop.
**Action:** When working in FastAPI async routes, use `asyncio.to_thread` for synchronous calls or switch to an async HTTP client (like `aiohttp` or `httpx`). Also, never permanently comment out essential platform-specific dependencies like `pywin32` during testing, ensure testing artifacts are deleted, and only merge intended optimizations.

## 2026-10-28 - Avoid synchronous network calls on the main thread in FastAPI
**Learning:** Calling synchronous blocking networking libraries (like `socket.connect`) inside a fast-polling `async def` FastAPI route completely bottlenecks the event loop, decreasing concurrency and slowing the application. Even when cached with TTLs, every cache miss introduces an event loop stall.
**Action:** When working in FastAPI async routes, wrap any unavoidable synchronous operations with `await asyncio.to_thread(...)` to offload them to background threads, freeing the main loop to process other connections.
