## 2026-10-08 - Caching Synchronous Operations
**Learning:** Found that `_check_network` performs a synchronous socket connection which would block the async event loop during frequent polls.
**Action:** Introduced a `time.monotonic()` TTL cache to prevent frequent blocking.
