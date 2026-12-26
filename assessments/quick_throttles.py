import hashlib
from collections.abc import Mapping

from django.utils.crypto import salted_hmac
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle
from config.benchmark_identity import validated_identity


class QuickVerifyIPThrottle(SimpleRateThrottle):
    """Limit failed sign-ins from one address.

    A slot is taken before the PIN is checked, so parallel guesses cannot slip
    past the limit, and handed back only when the sign-in succeeds. A slot that
    is kept expires after the window. `cache.add` makes each slot atomic.
    """

    scope = "quick_verify_ip"

    def get_cache_key(self, request, view):
        benchmark = validated_identity(request)
        ident = benchmark or self.get_ident(request)
        scope = "benchmark_" + self.scope if benchmark else self.scope
        return self.cache_format % {"scope": scope, "ident": hashlib.sha256(ident.encode()).hexdigest()}

    def allow_request(self, request, view):
        key = self.get_cache_key(request, view)
        now = self.timer()
        slots = [f"{key}:{number}" for number in range(self.num_requests)]
        taken = self.cache.get_many(slots)
        for slot in slots:
            if slot not in taken and self.cache.add(slot, now, self.duration):
                request._request.quick_verify_slot = slot
                return True
        self.oldest = min(taken.values(), default=now)
        return False

    def wait(self):
        return max(1, self.oldest + self.duration - self.timer())

    @classmethod
    def release(cls, request):
        slot = getattr(request._request, "quick_verify_slot", None)
        if slot:
            cls.cache.delete(slot)
            request._request.quick_verify_slot = None


class QuickVerifyIPTotalThrottle(SimpleRateThrottle):
    """A ceiling on all sign-ins from one address, since each one hashes a PIN."""

    scope = "quick_verify_ip_total"

    def get_cache_key(self, request, view):
        benchmark = validated_identity(request)
        ident = f"benchmark:{benchmark}" if benchmark else f"network:{self.get_ident(request)}"
        return self.cache_format % {"scope": self.scope, "ident": hashlib.sha256(ident.encode()).hexdigest()}


class QuickVerifyIdentifierThrottle(SimpleRateThrottle):
    scope = "quick_verify_identifier"

    def get_cache_key(self, request, view):
        data = request.data if isinstance(request.data, Mapping) else {}
        code = str(data.get("exam_code", ""))[:128].strip().upper()
        candidate = str(data.get("candidate_id", ""))[:128].strip().casefold()
        # Bind to IP: no global candidate lockout. Length-prefix each component.
        benchmark = validated_identity(request)
        parts = (benchmark or self.get_ident(request), code, candidate)
        digest = salted_hmac("quick-exam-verification", "".join(f"{len(part)}:{part}" for part in parts), algorithm="sha256").hexdigest()
        scope = "benchmark_" + self.scope if benchmark else self.scope
        return self.cache_format % {"scope": scope, "ident": digest}


class QuickSessionThrottle(ScopedRateThrottle):
    def get_cache_key(self, request, view):
        session_id = request.auth.quick_session.pk
        return self.cache_format % {"scope": self.scope, "ident": f"quick-session-{session_id}"}
