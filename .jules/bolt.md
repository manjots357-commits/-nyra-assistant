## 2024-10-07 - Synchronous psutil calls blocking FastAPI main thread
**Learning:** `psutil.cpu_percent(interval=0.2)` is a synchronous call that blocks the main thread for the duration of the interval. When used in a FastAPI endpoint that is polled frequently (like `/api/status`), this introduces a massive bottleneck.
**Action:** Use `interval=None` for `psutil.cpu_percent` in polling scenarios. It instantly returns the CPU utilization calculated since the last call without blocking the thread.

## 2024-10-10 - Network Socket Optimization in FastAPI Polling Routes
**Learning:** Even fast (~15ms) synchronous operations like `socket.connect` to a highly available DNS server (1.1.1.1) add up when they are part of a status payload generation that is polled continuously by the frontend. Since FastAPI runs `async def` routes on the main asyncio thread by default, this creates a performance bottleneck that can block other concurrent async operations.
**Action:** Always implement TTL caching for synchronous system/network checks that are polled frequently. A 15-second TTL on network checks reduces thread-blocking time per status request from ~15ms to ~0.005ms (microseconds) while maintaining perfectly acceptable accuracy for a system dashboard.

## 2026-10-10 - Asynchronous HTTP Request Optimization in FastAPI
**Learning:** I encountered an issue where synchronous HTTP requests using `urllib.request.urlopen` in a FastAPI `async def` route blocked the main asyncio event loop.
**Action:** When working in FastAPI async routes, use `asyncio.to_thread` for synchronous calls or switch to an async HTTP client (like `aiohttp` or `httpx`). Also, never permanently comment out essential platform-specific dependencies like `pywin32` during testing, ensure testing artifacts are deleted, and only merge intended optimizations.
