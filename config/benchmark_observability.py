"""Opt-in, bounded examination timings. Never retain request or SQL content.

Synchronous middleware: durations stop at response generation, not streaming
body delivery. Service timers are inclusive and are not commit/transaction timers.
"""
import json
import logging
import math
import os
import random
import time
import uuid
from contextlib import ExitStack
from contextvars import ContextVar
from functools import wraps

from django.conf import settings
from django.db import connections
from django.urls import resolve

logger = logging.getLogger("madaar.benchmark")
active_collector = ContextVar("madaar_benchmark_collector", default=None)

ROUTES = {
    "quick-verify": ("quick_verify", {"POST"}),
    "quick-session": ("quick_session", {"GET"}),
    "attempt-start": ("attempt_start", {"POST"}),
    "quick-start": ("attempt_start", {"POST"}),
    "attempt-detail": ("attempt_summary", {"GET"}),
    "quick-attempt-detail": ("attempt_summary", {"GET"}),
    "quick-current-attempt": ("attempt_summary", {"GET"}),
    "attempt-question-list": ("attempt_navigation", {"GET"}),
    "quick-questions": ("attempt_navigation", {"GET"}),
    "attempt-question-detail": ("question_retrieve", {"GET"}),
    "quick-question": ("question_retrieve", {"GET"}),
    "attempt-answer": ("answer_save", {"PUT", "PATCH"}),
    "quick-answer": ("answer_save", {"PUT", "PATCH"}),
    "attempt-review-flag": ("review_toggle", {"PATCH"}),
    "quick-review": ("review_toggle", {"PATCH"}),
    "attempt-integrity": ("integrity_event", {"GET", "POST"}),
    "quick-integrity": ("integrity_event", {"GET", "POST"}),
    "attempt-submit": ("attempt_submit", {"POST"}),
    "quick-submit": ("attempt_submit", {"POST"}),
}
SERVICE_NAMES = frozenset({"attempt_start_ms", "attempt_finalization_ms"})


def sample_rate(value):
    try:
        rate = float(value)
        return min(1.0, max(0.0, rate)) if math.isfinite(rate) else 0.0
    except (ValueError, TypeError, OverflowError):
        return 0.0


def environment_controls():
    enabled = os.getenv("BENCHMARK_OBSERVABILITY_ENABLED", "").strip().lower() in {"1", "true", "yes"}
    return enabled, sample_rate(os.getenv("BENCHMARK_SQL_SAMPLE_RATE", "0"))


def milliseconds(seconds):
    return round(min(86400000.0, max(0.0, seconds * 1000)), 3)


class Collector:
    def __init__(self, route, method, operation, sampled):
        self.record = {
            "event": "madaar_benchmark_request", "request_id": uuid.uuid4().hex,
            "route": route, "method": method, "operation": operation,
            "sql_sampled": sampled, "sql_count": 0, "sql_elapsed_ms": 0.0,
            "service_timings": {},
        }
        self.sql_seconds = 0.0
        self.depths = {}

    def sql(self, execute, sql, params, many, context):
        # Measurement failures never prevent or repeat the actual execution.
        try:
            started = time.perf_counter()
        except Exception:
            return execute(sql, params, many, context)
        try:
            return execute(sql, params, many, context)
        finally:
            try:
                self.record["sql_count"] = min(1000000, self.record["sql_count"] + 1)
                self.sql_seconds += max(0.0, time.perf_counter() - started)
            except Exception:
                pass


def observe_service(name):
    if name not in SERVICE_NAMES:
        raise ValueError("Unsupported benchmark service timer.")
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            try:
                collector = active_collector.get()
            except Exception:
                return function(*args, **kwargs)
            if collector is None:
                return function(*args, **kwargs)
            try:
                started = time.perf_counter()
                depth = collector.depths.get(name, 0)
                collector.depths[name] = depth + 1
            except Exception:
                return function(*args, **kwargs)
            try:
                return function(*args, **kwargs)
            finally:
                try:
                    collector.depths[name] = depth
                    if depth == 0:
                        timings = collector.record["service_timings"]
                        timings[name] = min(86400000.0, timings.get(name, 0.0) +
                                            milliseconds(time.perf_counter() - started))
                except Exception:
                    pass
        return wrapped
    return decorate


class BenchmarkObservabilityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Do not resolve routes, allocate collectors or attach SQL hooks when off.
        if not getattr(settings, "BENCHMARK_OBSERVABILITY_ENABLED", False):
            return self.get_response(request)
        stack, token, collector = ExitStack(), None, None
        try:
            started = time.perf_counter()
            match = resolve(request.path_info)
            route = match.url_name
            entry = ROUTES.get(route)
            if entry is None or request.method not in entry[1]:
                entry = None
            if entry is None:
                collector = None
            else:
                collector = self.prepare(route, request.method, entry[0], stack)
            if collector is not None:
                token = active_collector.set(collector)
        except Exception:
            # Only setup was inside this catch, never application execution.
            try:
                stack.close()
            except Exception:
                pass
            return self.get_response(request)
        if collector is None:
            return self.get_response(request)

        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            return response
        finally:
            try:
                stack.close()
            except Exception:
                pass
            try:
                active_collector.reset(token)
            except Exception:
                pass
            try:
                collector.record.update(
                    status=status, elapsed_ms=milliseconds(time.perf_counter() - started),
                    sql_elapsed_ms=milliseconds(collector.sql_seconds),
                )
                logger.info(json.dumps(collector.record, separators=(",", ":"), allow_nan=False))
            except Exception:
                # No recursive error logging and no application exception masking.
                pass

    def prepare(self, route, method, operation, stack):
        rate = sample_rate(getattr(settings, "BENCHMARK_SQL_SAMPLE_RATE", 0))
        sampled = rate > 0 and random.random() < rate
        collector = Collector(route, method, operation, sampled)
        if sampled:
            for connection in connections.all():
                stack.enter_context(connection.execute_wrapper(collector.sql))
        return collector
