# Capacity milestone: 5,000 candidates × 100 questions

The isolated CI workflow first measures real HTTP at 10, 50 and 100
concurrent exam attempts, in sequence. It stops on failure. It uses only
the disposable runner-local PostgreSQL, Redis, Gunicorn and Celery services,
synthetic PINs, and real application endpoints. No production or hosted target
can be selected. Reports include latency, errors, synchronized start/submit
windows and exact persisted answer reconciliation. Shared loopback IP
throttles are adjusted only in the dedicated CI settings; no deployed settings
change. The workload is accelerated, not endurance or hosted capacity evidence.

The frontend unit test exercises up to 5,000 separate caches, 100 questions
each without network requests. It is not a concurrent HTTP or browser test.

Next gates: develop a bounded asynchronous/distributed generator for
500, 1,000, 2,500 and 5,000 users, validate generator capacity, and run on a
dedicated authorized representative staging backend/database. Include
two-hour pacing, synchronized start/submit, interruption and expiry,
cross-candidate access checks, CPU/memory/DB/queue monitoring and end-to-end
browser click-to-render timings. Never target production. Obtain owner
approval for any additional paid provisioned infrastructure. No capacity
claim until the applicable independent tests and reconciliation pass.
