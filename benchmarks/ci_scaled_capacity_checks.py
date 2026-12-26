"""Transport-free tests, run explicitly by the scaled CI job."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks.ci_scaled_capacity import (
    GateError, Metrics, VirtualCandidate, read_manifest, phase,
)


class ScaleTests(unittest.TestCase):
    def test_manifest_identity_and_exact_size(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            rows = [{"candidate_label": f"capacity-{i:04d}", "candidate_id": f"CAP{i:04d}",
                     "exam_code": "CAPACITY-V1-500-R0001", "pin": "synthetic-only"}
                    for i in range(1, 501)]
            path.write_text(json.dumps(rows))
            self.assertEqual(len(read_manifest(path, 500)), 500)
            rows[1]["candidate_id"] = rows[0]["candidate_id"]
            path.write_text(json.dumps(rows))
            with self.assertRaises(GateError):
                read_manifest(path, 500)
            with self.assertRaises(GateError):
                read_manifest(path, 1)

    def test_metrics_include_failure_and_latency(self):
        import time
        metrics = Metrics()
        metrics.record("attempt_start", time.monotonic() - .05, 201, True, {"ci_entry_ms": 30.0})
        metrics.record("attempt_start", time.monotonic() - .1, 503, False)
        report = metrics.report()
        self.assertEqual(report["operations"]["attempt_start"]["failures"], 1)
        self.assertEqual(report["operations"]["attempt_start"]["stage_timings_ms"]["ci_entry_ms"], {"samples": 1, "p95_ms": 30.0})
        self.assertGreaterEqual(report["operations"]["attempt_start"]["p95_ms"], 100)

    def test_cpu_demand_summary_includes_exact_aggregate(self):
        import time
        metrics = Metrics()
        metrics.record("quick_verify", time.monotonic() - .15, 200, True, {"ci_thread_cpu_ms": 110.0})
        metrics.record("quick_verify", time.monotonic() - .18, 200, True, {"ci_thread_cpu_ms": 150.0})
        cpu = metrics.report()["operations"]["quick_verify"]["stage_timings_ms"]["ci_thread_cpu_ms"]
        self.assertEqual(cpu, {"samples": 2, "p95_ms": 150.0, "min_ms": 110.0, "total_ms": 260.0, "mean_ms": 130.0})

    def test_phase_does_not_advance_after_failure(self):
        async def fail():
            raise GateError("synthetic")
        with self.assertRaises(GateError):
            asyncio.run(phase("fake", [fail()], Metrics()))

    def test_external_path_rejected_without_transport(self):
        async def check():
            candidate = VirtualCandidate(None, 0, None, Metrics())
            for path in ("https://example.invalid", "../outside", "/other", "foo?bar"):
                with self.assertRaises(GateError):
                    await candidate.request("invalid", path)
        asyncio.run(check())

    def test_pacing_and_answer_rules(self):
        async def check():
            candidate = VirtualCandidate(None, 0, None, Metrics())
            candidate.ordered = list(range(1, 101))
            async def read(qid):
                return {"id": qid, "question": {"question_type": "multiple_choice"},
                        "options": [{"id": 1}, {"id": 2}]}
            async def save(qid, selected):
                candidate.answers[qid] = tuple(selected)
            async def sleep(_):
                pass
            candidate.read_question = read
            candidate.save = save
            with patch("benchmarks.ci_scaled_capacity.asyncio.sleep", sleep):
                await candidate.answer_all()
            self.assertEqual(len(candidate.answers), 100)
            self.assertEqual(candidate.answers[1], (2,))
            self.assertEqual(candidate.answers[12], (2,))
        asyncio.run(check())
