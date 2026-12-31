"""Emit only aggregate allowlisted telemetry from disposable CI logs."""
import json
import math
import sys
from collections import defaultdict

from config.benchmark_observability import ROUTES


def p95(values):
    return round(sorted(values)[max(0, math.ceil(len(values) * .95) - 1)], 3) if values else None


def main(path):
    operations = {entry[0] for entry in ROUTES.values()}
    rows = defaultdict(list)
    with open(path, encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if not line.startswith('{"event":"madaar_benchmark_request",'):
                continue
            try:
                row = json.loads(line)
                if row.get("operation") in operations and row.get("sql_sampled") is True:
                    values = tuple(row[key] for key in ("elapsed_ms", "sql_elapsed_ms", "sql_count"))
                    if all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in values):
                        rows[row["operation"]].append(values)
            except (ValueError, KeyError, TypeError):
                continue
    print(json.dumps({"sampled_server_timings": {
        operation: {"samples": len(samples), "server_p95_ms": p95([s[0] for s in samples]),
                    "sql_p95_ms": p95([s[1] for s in samples]), "sql_count_p95": p95([s[2] for s in samples])}
        for operation, samples in sorted(rows.items())
    }}, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1])
