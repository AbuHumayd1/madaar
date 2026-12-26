"""Loopback-only timing header for matched HTTP diagnostics.

Loaded exclusively by guarded disposable CI settings. No identifiers, SQL,
credentials, or request data are emitted. Timing excludes network transfer.
"""
import time


class CapacityTimingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        entered_ns = time.perf_counter_ns()
        started = time.perf_counter()
        cpu_started = time.thread_time()
        response = self.get_response(request)
        response["X-Madaar-CI-Thread-CPU-Ms"] = f"{(time.thread_time() - cpu_started) * 1000:.3f}"
        # Client and worker share the runner's monotonic clock. This is entry
        # delay (client scheduling + socket/accept + worker dispatch), not pure
        # Gunicorn queue time. Never trust this header for an application decision.
        try:
            sent = int(request.META.get("HTTP_X_MADAAR_CI_SENT_NS", ""))
            delay = (entered_ns - sent) / 1_000_000
            if 0 <= delay <= 120_000:
                response["X-Madaar-CI-Entry-Ms"] = f"{delay:.3f}"
        except (ValueError, TypeError):
            pass
        response["X-Madaar-CI-App-Ms"] = f"{(time.perf_counter() - started) * 1000:.3f}"
        return response
