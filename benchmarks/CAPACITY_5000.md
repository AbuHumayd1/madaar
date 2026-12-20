# Capacity milestone: 5,000 candidates × 100 questions

The isolated CI workflow measures actual HTTP at 10, 50 and 100 concurrent
exam attempts, then 500, 1,000, 2,500 and 5,000 **only if all preceding
gates pass**. No external target is configurable. The scaled job has its
own fixed, disposable runner-local PostgreSQL/Redis services and starts from
an empty database; it uses an asynchronous generator rather than thousands
of threads, isolated real PIN/cookie/CSRF sessions, concurrent verification,
start and submit barriers, independent answer pacing, question rereads,
cross-candidate authorization checks, and exact persisted-answer
reconciliation with asynchronous grading. The 100-candidate staging
harness ceiling is unchanged. Larger fixtures are restricted to the exact
GitHub Actions CI settings and loopback database. Shared-IP throttles are
adjusted only in the guarded CI settings, not deployment settings.
The test reports p95/p99 latency, errors, launch windows and generator lag.
A failure stops the progression; never treat an unrun cohort as passed.

This is accelerated, single-runner HTTP evidence, not hosted production
capacity or browser click-to-render latency. The frontend cache test is
separate. A two-hour endurance test, degraded connectivity, timed expiry,
representative hosted infrastructure, and browser navigation measurement
remain required before approving a real 5,000-person exam. No production
traffic or paid hosted resources are authorized.
