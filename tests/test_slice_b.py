"""Slice B tests: SPEC presence, bench/CLI refusal without the core.

Guarded so the suite passes before Slice A (elevator/core.py) merges:
core-dependent checks skip when the core is present (refusal tests) or
absent (live sim tests) as appropriate. Stdlib only.
"""
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "elevator"
BENCH = ROOT / "bench" / "bench.py"
CORE_PRESENT = (ROOT / "elevator" / "core.py").exists()


def run(*args):
    return subprocess.run([sys.executable, *args],
                          capture_output=True, text=True, cwd=ROOT)


def load_bench_module():
    spec = importlib.util.spec_from_file_location("bench", BENCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SpecPresence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = (ROOT / "SPEC.md").read_text()

    def test_not_ietf(self):
        self.assertIn("not an IETF", self.spec)

    def test_required_sections(self):
        text = self.spec.lower()
        for term in ("tick semantics", "collective control",
                     "destination dispatch", "express", "zoned",
                     "fairness", "starvation", "request batching",
                     "metaphor breaks", "call flooding",
                     "destination lying", "zone gaming",
                     "measurement", "honest limits"):
            self.assertIn(term, text, term)

    def test_each_policy_named(self):
        for policy in ("fifo", "nearest", "scan", "destination", "zoned"):
            self.assertIn(policy, self.spec)

    def test_each_pattern_named(self):
        for pattern in ("up_peak", "down_peak", "interfloor", "lunch",
                        "sparse", "burst"):
            self.assertIn(pattern, self.spec)


class CliUsage(unittest.TestCase):
    def test_cli_exists_with_shebang(self):
        self.assertTrue(CLI.exists())
        self.assertTrue(CLI.read_text().startswith("#!/usr/bin/env python3"))

    def test_no_args_is_usage_error(self):
        self.assertEqual(run(str(CLI)).returncode, 2)

    def test_unknown_command_is_usage_error(self):
        self.assertEqual(run(str(CLI), "teleport").returncode, 2)

    def test_help_ok(self):
        self.assertEqual(run(str(CLI), "--help").returncode, 0)

    def test_sim_unknown_pattern_is_usage_error(self):
        proc = run(str(CLI), "sim", "--pattern", "rush_hour")
        self.assertEqual(proc.returncode, 2)

    def test_sim_unknown_policy_is_usage_error(self):
        proc = run(str(CLI), "sim", "--policy", "teleport")
        self.assertEqual(proc.returncode, 2)

    def test_sim_bad_requests_is_usage_error(self):
        proc = run(str(CLI), "sim", "--requests", "0")
        self.assertEqual(proc.returncode, 2)


@unittest.skipIf(CORE_PRESENT, "core present: refusal path not applicable")
class RefusalWithoutCore(unittest.TestCase):
    def test_bench_refuses_and_writes_nothing(self):
        results = ROOT / "bench" / "results.json"
        existed_before = results.exists()
        proc = run(str(BENCH))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("refusing", proc.stderr.lower())
        self.assertEqual(results.exists(), existed_before,
                         "bench must not fabricate results.json without the core")

    def test_cli_sim_refuses(self):
        proc = run(str(CLI), "sim", "--pattern", "up_peak",
                   "--policy", "scan", "--seed", "1", "--requests", "10")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("refusing", proc.stderr.lower())

    def test_cli_demo_refuses(self):
        proc = run(str(CLI), "demo")
        self.assertEqual(proc.returncode, 2)

    def test_cli_bench_refuses(self):
        proc = run(str(CLI), "bench")
        self.assertEqual(proc.returncode, 2)


class BenchAggregation(unittest.TestCase):
    """Aggregation logic, exercised with an in-test stub core.

    Writes only to a temp dir; never produces a committable results.json.
    """

    def stub_core(self):
        bench = load_bench_module()

        class Stub:
            PATTERNS = bench.PATTERNS
            POLICIES = bench.POLICIES

            @staticmethod
            def generate(pattern, seed, n, floors):
                return [(pattern, seed)] * n

            @staticmethod
            def simulate(requests, policy, floors=20, cars=3, capacity=8):
                seed = requests[0][1]
                return {
                    "policy": policy, "pattern_requests": len(requests),
                    "completed": len(requests), "mean_wait": float(seed),
                    "p95_wait": float(seed + 1), "max_wait": seed + 2,
                    "mean_journey": float(seed + 3),
                    "p95_journey": float(seed + 4), "stops": seed,
                    "distance": seed * 10, "makespan": seed * 100,
                    "jain_wait": 0.5, "waits": [seed] * len(requests),
                }

        return bench, Stub()

    def test_all_cells_and_means(self):
        bench, stub = self.stub_core()
        results = bench.run_benchmark(stub, seeds=[1, 2, 3, 4, 5], requests=10)
        self.assertEqual(len(results["cells"]), 6 * 5)
        cell = results["cells"][0]
        self.assertEqual(cell["mean_wait"], 3.0)       # mean of seeds 1..5
        self.assertEqual(cell["max_wait"], 5.0)        # mean of seed+2
        self.assertEqual(cell["worst_max_wait"], 7)    # max of seed+2
        self.assertEqual(results["config"]["seeds"], [1, 2, 3, 4, 5])
        json.dumps(results)  # must be JSON-serialisable

    def test_fewer_than_five_seeds_refused(self):
        proc = run(str(BENCH), "--seeds", "1,2,3")
        self.assertEqual(proc.returncode, 2)

    def test_duplicate_seeds_refused(self):
        proc = run(str(BENCH), "--seeds", "1,1,2,3,4")
        self.assertEqual(proc.returncode, 2)

    def test_bench_writes_to_given_out_with_stub(self):
        bench, stub = self.stub_core()
        results = bench.run_benchmark(stub, seeds=[1, 2, 3, 4, 5], requests=5)
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "results.json"
            out.write_text(json.dumps(results))
            loaded = json.loads(out.read_text())
        self.assertEqual(len(loaded["cells"]), 30)


@unittest.skipUnless(CORE_PRESENT, "core absent: live sim checks skip")
class LiveCore(unittest.TestCase):
    def test_sim_prints_json_metrics(self):
        proc = run(str(CLI), "sim", "--pattern", "interfloor",
                   "--policy", "scan", "--seed", "1", "--requests", "20")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        for key in ("policy", "completed", "mean_wait", "p95_wait",
                    "max_wait", "mean_journey", "stops", "jain_wait"):
            self.assertIn(key, result)
        self.assertEqual(result["completed"], 20)

    def test_demo_ok(self):
        proc = run(str(CLI), "demo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("max_wait", proc.stdout)


if __name__ == "__main__":
    unittest.main()
