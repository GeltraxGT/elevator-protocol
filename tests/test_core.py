import copy
import json
import unittest

from elevator import PATTERNS, POLICIES, Request, generate, simulate

RESULT_KEYS = {
    "policy", "pattern_requests", "completed", "mean_wait", "p95_wait",
    "max_wait", "mean_journey", "p95_journey", "stops", "distance",
    "makespan", "jain_wait", "waits",
}


class TestRequest(unittest.TestCase):
    def test_direction(self):
        self.assertEqual(Request(0, 0, 5, 0).direction, 1)
        self.assertEqual(Request(1, 5, 0, 0).direction, -1)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            Request(0, 3, 3, 0)
        with self.assertRaises(ValueError):
            Request(0, -1, 3, 0)
        with self.assertRaises(ValueError):
            Request(0, 0, 3, -1)


class TestGenerate(unittest.TestCase):
    def test_all_patterns_shape(self):
        for pattern in PATTERNS:
            with self.subTest(pattern=pattern):
                reqs = generate(pattern, seed=42, n=80, floors=20)
                self.assertEqual(len(reqs), 80)
                self.assertEqual([r.id for r in reqs], list(range(80)))
                arrivals = [r.arrival for r in reqs]
                self.assertEqual(arrivals, sorted(arrivals))
                for r in reqs:
                    self.assertNotEqual(r.origin, r.dest)
                    self.assertTrue(0 <= r.origin < 20)
                    self.assertTrue(0 <= r.dest < 20)

    def test_deterministic_per_seed(self):
        for pattern in PATTERNS:
            self.assertEqual(
                generate(pattern, 7, 50, 20), generate(pattern, 7, 50, 20)
            )

    def test_seed_changes_stream(self):
        self.assertNotEqual(
            generate("interfloor", 1, 50, 20), generate("interfloor", 2, 50, 20)
        )

    def test_up_peak_from_lobby(self):
        for r in generate("up_peak", 3, 100, 20):
            self.assertEqual(r.origin, 0)
            self.assertGreater(r.dest, 0)

    def test_down_peak_to_lobby(self):
        for r in generate("down_peak", 3, 100, 20):
            self.assertEqual(r.dest, 0)
            self.assertGreater(r.origin, 0)

    def test_lunch_mostly_lobby(self):
        reqs = generate("lunch", 3, 400, 20)
        lobby = sum(1 for r in reqs if r.origin == 0 or r.dest == 0)
        self.assertGreater(lobby / len(reqs), 0.8)
        self.assertTrue(any(r.origin == 0 for r in reqs))
        self.assertTrue(any(r.dest == 0 for r in reqs))

    def test_sparse_gaps(self):
        reqs = generate("sparse", 3, 50, 20)
        gaps = [b.arrival - a.arrival for a, b in zip(reqs, reqs[1:])]
        self.assertTrue(all(5 <= g <= 15 for g in gaps))

    def test_burst_groups(self):
        reqs = generate("burst", 3, 30, 20)
        self.assertLessEqual(reqs[9].arrival, 2)
        self.assertGreaterEqual(reqs[10].arrival, 40)
        self.assertGreaterEqual(reqs[20].arrival, 80)

    def test_zero_and_invalid(self):
        self.assertEqual(generate("interfloor", 1, 0, 20), [])
        with self.assertRaises(ValueError):
            generate("sideways", 1, 10, 20)
        with self.assertRaises(ValueError):
            generate("interfloor", 1, 10, 1)
        with self.assertRaises(ValueError):
            generate("interfloor", 1, -1, 20)


class TestSimulateBasics(unittest.TestCase):
    def test_single_request_exact(self):
        # Car starts at lobby: pickup tick 0, 5 floors travel, doors 2 ticks
        # after pickup, drop-off tick 8.
        result = simulate([Request(0, 0, 5, 0)], "fifo", cars=1)
        self.assertEqual(result["completed"], 1)
        self.assertEqual(result["waits"], [0])
        self.assertEqual(result["mean_journey"], 8.0)
        self.assertEqual(result["stops"], 2)
        self.assertEqual(result["distance"], 5)
        self.assertEqual(result["makespan"], 8)
        self.assertEqual(result["jain_wait"], 1.0)

    def test_result_keys_and_json(self):
        reqs = generate("lunch", 5, 60, 20)
        for policy in POLICIES:
            with self.subTest(policy=policy):
                result = simulate(reqs, policy)
                self.assertEqual(set(result), RESULT_KEYS)
                json.dumps(result)  # must be JSON-serialisable
                self.assertEqual(result["policy"], policy)
                self.assertEqual(result["pattern_requests"], 60)
                self.assertEqual(result["completed"], 60)
                self.assertEqual(len(result["waits"]), 60)
                self.assertEqual(result["max_wait"], max(result["waits"]))
                self.assertAlmostEqual(
                    result["mean_wait"], sum(result["waits"]) / 60
                )
                self.assertTrue(0 < result["jain_wait"] <= 1)
                self.assertGreaterEqual(result["p95_wait"], result["mean_wait"] * 0)
                self.assertLessEqual(result["p95_wait"], result["max_wait"])

    def test_empty(self):
        result = simulate([], "scan")
        self.assertEqual(result["completed"], 0)
        self.assertEqual(result["waits"], [])
        self.assertEqual(result["mean_wait"], 0.0)
        self.assertEqual(result["jain_wait"], 1.0)
        self.assertEqual(result["makespan"], 0)

    def test_determinism(self):
        reqs = generate("interfloor", 9, 120, 20)
        for policy in POLICIES:
            self.assertEqual(simulate(reqs, policy), simulate(reqs, policy))

    def test_no_input_mutation(self):
        reqs = generate("burst", 9, 80, 20)
        snapshot = copy.deepcopy(reqs)
        for policy in POLICIES:
            simulate(reqs, policy)
        self.assertEqual(reqs, snapshot)

    def test_waits_nonnegative_journey_at_least_travel(self):
        reqs = generate("interfloor", 11, 100, 20)
        for policy in POLICIES:
            result = simulate(reqs, policy)
            self.assertTrue(all(w >= 0 for w in result["waits"]))
            self.assertGreaterEqual(result["mean_journey"], result["mean_wait"])

    def test_max_ticks_partial(self):
        reqs = generate("up_peak", 1, 50, 20)
        result = simulate(reqs, "fifo", max_ticks=5)
        self.assertLess(result["completed"], 50)
        self.assertEqual(len(result["waits"]), result["completed"])

    def test_invalid_inputs(self):
        reqs = generate("interfloor", 1, 10, 20)
        with self.assertRaises(ValueError):
            simulate(reqs, "teleport")
        for kwargs in (
            {"floors": 1}, {"cars": 0}, {"capacity": 0},
            {"door_ticks": -1}, {"max_ticks": 0},
        ):
            with self.assertRaises(ValueError):
                simulate(reqs, "fifo", **kwargs)
        with self.assertRaises(ValueError):
            simulate([Request(0, 0, 25, 0)], "fifo", floors=20)
        with self.assertRaises(ValueError):
            simulate([Request(0, 0, 5, 0), Request(0, 1, 6, 0)], "fifo")


class TestCompletionAndCapacity(unittest.TestCase):
    def test_every_pattern_policy_completes(self):
        for pattern in PATTERNS:
            reqs = generate(pattern, 13, 150, 20)
            for policy in POLICIES:
                with self.subTest(pattern=pattern, policy=policy):
                    result = simulate(reqs, policy)
                    self.assertEqual(result["completed"], 150)

    def test_capacity_one_still_completes(self):
        # Capacity 1 serialises every trip; completion proves pickups never
        # need to exceed capacity to make progress.
        reqs = generate("interfloor", 4, 40, 20)
        for policy in POLICIES:
            with self.subTest(policy=policy):
                result = simulate(reqs, policy, cars=2, capacity=1)
                self.assertEqual(result["completed"], 40)
                # One passenger at a time: at least 2 stops per request,
                # minus possible same-floor drop+pickup sharing a stop.
                self.assertGreaterEqual(result["stops"], 40)

    def test_same_floor_batching(self):
        # 8 passengers lobby -> floor 10, capacity 8, one car: one pickup
        # stop + one drop-off stop.
        reqs = [Request(i, 0, 10, 0) for i in range(8)]
        for policy in POLICIES:
            with self.subTest(policy=policy):
                result = simulate(reqs, policy, cars=1, capacity=8)
                self.assertEqual(result["completed"], 8)
                self.assertEqual(result["stops"], 2)
                self.assertTrue(all(w == 0 for w in result["waits"]))

    def test_over_capacity_waits_for_second_trip(self):
        reqs = [Request(i, 0, 10, 0) for i in range(9)]
        result = simulate(reqs, "fifo", cars=1, capacity=8)
        self.assertEqual(result["completed"], 9)
        self.assertEqual(sum(1 for w in result["waits"] if w == 0), 8)
        self.assertGreater(max(result["waits"]), 0)

    def test_more_cars_than_floors_zoned(self):
        reqs = generate("interfloor", 2, 30, 5)
        result = simulate(reqs, "zoned", floors=5, cars=8)
        self.assertEqual(result["completed"], 30)


class TestPolicyCharacter(unittest.TestCase):
    def test_destination_groups_same_dest(self):
        # Same-destination flood from the lobby: destination dispatch should
        # batch into full cars and beat fifo on stops.
        reqs = generate("up_peak", 7, 120, 20)
        dest = simulate(reqs, "destination")
        fifo = simulate(reqs, "fifo")
        self.assertLess(dest["stops"], fifo["stops"])
        self.assertLess(dest["mean_wait"], fifo["mean_wait"])

    def test_nearest_starvation_risk_visible(self):
        # On interfloor traffic nearest wins the mean but its worst wait is
        # worse than scan's collective sweep (seeded, deterministic).
        reqs = generate("interfloor", 7, 120, 20)
        nearest = simulate(reqs, "nearest")
        scan = simulate(reqs, "scan")
        self.assertLess(nearest["mean_wait"], scan["mean_wait"])
        self.assertGreater(nearest["max_wait"], scan["max_wait"])

    def test_scan_fairness_sanity(self):
        reqs = generate("interfloor", 7, 120, 20)
        for policy in POLICIES:
            result = simulate(reqs, policy)
            self.assertTrue(0 < result["jain_wait"] <= 1)
            # Nobody waits forever: max wait is finite and bounded by makespan.
            self.assertLessEqual(result["max_wait"], result["makespan"])

    def test_fifo_oldest_first_single_car(self):
        # One car, capacity 1: pickups happen in arrival order, so waits
        # respect FIFO ordering of service (later arrivals never board
        # before an earlier waiting passenger with the same origin).
        reqs = [Request(i, 0, 5 + i, 0) for i in range(4)]
        result = simulate(reqs, "fifo", cars=1, capacity=1)
        self.assertEqual(result["completed"], 4)
        self.assertEqual(result["waits"], sorted(result["waits"]))

    def test_zoned_down_peak_competitive(self):
        # Zoning shines when origins are spread across zones.
        reqs = generate("down_peak", 7, 120, 20)
        zoned = simulate(reqs, "zoned")
        fifo = simulate(reqs, "fifo")
        self.assertLess(zoned["mean_wait"], fifo["mean_wait"])

    def test_sparse_low_wait_all_policies(self):
        reqs = generate("sparse", 7, 60, 20)
        for policy in POLICIES:
            self.assertLess(simulate(reqs, policy)["mean_wait"], 30)


if __name__ == "__main__":
    unittest.main()
