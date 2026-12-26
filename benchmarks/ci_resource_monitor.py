"""Aggregate loopback runner telemetry, with no SQL or candidate data in logs."""
import argparse
import json
import os
import subprocess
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


def child_pids(parent):
    try:
        return [int(pid) for pid in Path(f"/proc/{parent}/task/{parent}/children").read_text().split()]
    except (OSError, ValueError):
        return []


def numeric_accounting(pid):
    """Host process CPU ticks, memory and thread scheduler counters only."""
    try:
        # /proc stat's comm can contain spaces; everything after the last
        # ")" is a fixed numeric/state schema. No comm or argv is emitted.
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        sched_run_ns = sched_wait_ns = sched_slices = sched_threads = 0
        for task in Path(f"/proc/{pid}/task").iterdir():
            try:
                running, waiting, slices = map(int, (task / "schedstat").read_text().split()[:3])
            except (OSError, ValueError):
                continue
            sched_run_ns += running
            sched_wait_ns += waiting
            sched_slices += slices
            sched_threads += 1
        return {"pid": pid, "user_ticks": int(fields[11]), "system_ticks": int(fields[12]),
                "threads": int(fields[17]), "rss_pages": int(fields[21]),
                "last_cpu": int(fields[36]), "sched_run_ns": sched_run_ns,
                "sched_wait_ns": sched_wait_ns, "sched_slices": sched_slices,
                "sched_threads": sched_threads}
    except (OSError, ValueError, IndexError):
        return None


def role_accounting(args):
    # A GitHub-hosted disposable runner provides the PostgreSQL service
    # container on this host. Only process IDs and numeric accounting are read.
    postgres = subprocess.run(["ps", "-C", "postgres", "-o", "pid="],
                              capture_output=True, text=True, check=False, timeout=2).stdout.split()
    roles = {"lifecycle_workers": child_pids(args.masters[0]),
             "interactive_workers": child_pids(args.masters[1]),
             "load_generator": [args.load_generator] if args.load_generator else [],
             "grading": ([args.grading_worker] + child_pids(args.grading_worker)) if args.grading_worker else [],
             "proxy": ([args.proxy] + child_pids(args.proxy)) if args.proxy else [],
             "postgres": [int(pid) for pid in postgres if pid.isdigit()],
             "monitor": [os.getpid()]}
    return {role: [row for pid in pids if (row := numeric_accounting(pid)) is not None]
            for role, pids in roles.items()}


def main():
    if (os.getenv("GITHUB_ACTIONS") != "true"
        or os.getenv("GITHUB_REPOSITORY", "").casefold() != "abuhumayd1/madaar"
        or os.getenv("DATABASE_URL") != DSN):
        raise SystemExit("Disposable CI only")
    parser = argparse.ArgumentParser()
    parser.add_argument("masters", nargs=2, type=int)
    parser.add_argument("--load-generator", type=int)
    parser.add_argument("--grading-worker", type=int)
    parser.add_argument("--proxy", type=int)
    args = parser.parse_args()
    masters = args.masters
    with psycopg.connect(DSN, autocommit=True, connect_timeout=5) as conn:
        while all(Path(f"/proc/{master}").exists() for master in masters):
            now = time.perf_counter_ns()
            cpu = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
            pressure = {}
            for kind in ("cpu", "memory", "io"):
                path = Path(f"/proc/pressure/{kind}")
                if path.exists():
                    pressure[kind] = path.read_text().splitlines()
            socket = subprocess.run(["ss", "-lnt", "( sport = :8765 or sport = :8766 or sport = :8767 )"], capture_output=True,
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
                              "db_states": db, "db_max_connections": max_connections,
                              "clock_ticks_per_second": os.sysconf("SC_CLK_TCK"),
                              "page_size_bytes": os.sysconf("SC_PAGE_SIZE"),
                              "role_cpu_and_scheduling": role_accounting(args)}), flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
