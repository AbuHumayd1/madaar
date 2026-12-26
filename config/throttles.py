from rest_framework.throttling import AnonRateThrottle

from .benchmark_identity import validated_identity


class BenchmarkAwareAnonRateThrottle(AnonRateThrottle):
    """Same anonymous scope/rate; only internally validated grants change identity."""

    def get_ident(self, request):
        return validated_identity(request) or super().get_ident(request)

    def get_cache_key(self, request, view):
        key = super().get_cache_key(request, view)
        identity = validated_identity(request)
        if key is not None and identity:
            # Separate key namespace: untrusted XFF text must never impersonate a grant.
            return self.cache_format % {"scope": "benchmark_" + self.scope, "ident": identity}
        return key


class PublicBootstrapThrottle(BenchmarkAwareAnonRateThrottle):
    """Cheap requests every examination page makes before and after signing in.

    A whole examination hall shares one address, so these cannot use the small
    general anonymous budget. No credential is checked by these requests.
    """

    scope = "public_bootstrap"
