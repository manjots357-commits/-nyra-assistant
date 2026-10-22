## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.

## 2026-10-10 - Asynchronous HTTP Request Optimization in FastAPI
**Learning:** I encountered an issue where synchronous HTTP requests using `urllib.request.urlopen` in a FastAPI `async def` route blocked the main asyncio event loop.
**Action:** When working in FastAPI async routes, use `asyncio.to_thread` for synchronous calls or switch to an async HTTP client (like `aiohttp` or `httpx`). Also, never permanently comment out essential platform-specific dependencies like `pywin32` during testing, ensure testing artifacts are deleted, and only merge intended optimizations.

## 2024-10-22 - Fast API Blocking Calls in Polling Endpoints
**Learning:** Polling endpoints in FastAPI, such as `/api/status`, should avoid any synchronous blocking calls. Even minor latency (like `socket.connect` for network checks) inside a frequently hit synchronous function can block the main `asyncio` event loop.
**Action:** When working in FastAPI async routes, wrap synchronous blocking operations (e.g., `get_system_status`) using `await asyncio.to_thread` and ensure the endpoint itself is an `async def` function to keep the server non-blocking.
