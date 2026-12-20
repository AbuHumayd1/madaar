"""Loopback-only timing header for matched HTTP diagnostics.

Loaded exclusively by guarded disposable CI settings. No identifiers, SQL,
credentials, or request data are emitted. Timing excludes network transfer.
"""
import time


class CapacityTimingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.perf_counter()
        response = self.get_response(request)
        response["X-Madaar-CI-App-Ms"] = f"{(time.perf_counter() - started) * 1000:.3f}"
        return response
