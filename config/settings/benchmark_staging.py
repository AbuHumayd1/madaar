"""Explicit isolated-staging benchmark deployment; never use in production."""
from .production import *
from config.benchmark_identity import activation_configuration

BENCHMARK_IDENTITY_POLICY, MADAAR_BENCHMARK_SIGNING_KEY = activation_configuration(globals())
BENCHMARK_IDENTITY_ENABLED = True
MIDDLEWARE = ["config.benchmark_identity.BenchmarkIdentityMiddleware", *MIDDLEWARE]
