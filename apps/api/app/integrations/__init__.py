"""Adapters for external data services (blueprint §8.3, §9).

Rules every adapter follows (DATA-08, DATA-12, §7):
- a timeout, at most 2 retries with backoff, response validation, a TTL cache;
- never raise into callers: return a result or a typed `Unavailable`;
- polite use: identifying User-Agent with contact, throttling, caching.
"""
