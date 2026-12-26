"""Aggregate loopback runner telemetry, with no SQL or candidate data in logs."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg

DSN = "postgresql://madaar_capacity_ci:ci-only@127.0.0.1:5432/madaar_capacity_ci"


def process_stats(master):
    children = Path(f"/proc/{master}/task/{master}/children").read_text().split()
    if not children:
        return []
    # Only numeric accounting, never process arguments or environment.
    result = subprocess.run(["ps", "-o", "nlwp=,rss=,time=", "-p", ",".join(children)],
                            capture_output=True, text=True, check=False, timeout=2)
    return [line.split() for line in result.stdout.splitlines() if line.strip()]


def main():
    if (os.getenv("GITHUB_ACTIONS") != "true"
        or os.getenv("GITHUB_REPOSITORY", "").casefold() != "abuhumayd1/madaar"
        or os.getenv("DATABASE_URL") != DSN):
        raise SystemExit("Disposable CI only")
    masters = [int(value) for value in sys.argv[1:]]
    if not masters:
        raise SystemExit('Worker master PID required')
    with psycopg.connect(DSN, autocommit=True, connect_timeout=5) as conn:
        while all(Path(f"/proc/{master}").exists() for master in masters):
            now = time.perf_counter_ns()
            cpu = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
            pressure = {}
            for kind in ("cpu", "memory", "io"):
                path = Path(f"/proc/pressure/{kind}")
                if path.exists():
                    pressure[kind] = path.read_text().splitlines()
            socket = subprocess.run(["ss", "-lnt", "( sport = :8765 or sport = :8766 or sport = :8767 or sport = :8768 )"], capture_output=True,
                                    text=True, check=False, timeout=2).stdout.splitlines()[1:]
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT state, wait_event_type, count(*)
                    FROM pg_stat_activity
                    WHERE datname = current_database() AND pid <> pg_backend_pid()
                    GROUP BY state, wait_event_type ORDER BY state, wait_event_type
                """)
                db = cursor.fetchall()
                cursor.execute("SHOW max_connections")
                max_connections = int(cursor.fetchone()[0])
            print(json.dumps({"resource_sample_ns": now, "cpu_ticks": cpu,
                              "pressure": pressure, "listen_queue": [line.split()[:4] for line in socket],
                              "worker_threads_rss_cpu_time": {str(master): process_stats(master) for master in masters},
                              "db_states": db, "db_max_connections": max_connections}), flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
