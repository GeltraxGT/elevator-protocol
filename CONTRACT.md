# CONTRACT — Elevator Protocol (binding)

Owner confirmation (2026-12-13), relay verbatim to workers:
"I confirm you may go ahead in all ten crazy-slate-6 clones despite the execution-risk check: write and run code, PRs, merge, benchmarks, deploy Pages"

GeltraxGT only. Never Geltrax69. No backdating. Never credentials.
Python stdlib only. Tests: `python3 -m unittest discover -s tests -v` (3.10 + 3.12).

## Idea
Request batching as elevator scheduling. Requests are passengers: origin floor =
source shard/queue, destination = target, a worker car sweeps and batches.
Policies: FIFO, nearest-first (SSTF), SCAN/LOOK collective control,
destination dispatch (group by destination at call time), zoned express
(cars assigned floor zones, express skip). Fairness (max wait / starvation)
vs mean wait is the headline trade-off.

## Slice A — core (`elevator/__init__.py`, `elevator/core.py`, tests)
Deterministic discrete-tick simulation. Required public API:

- `Request` dataclass: `id:int, origin:int, dest:int, arrival:int`
  (origin != dest; direction property +1/-1).
- `generate(pattern:str, seed:int, n:int, floors:int) -> list[Request]`
  patterns: `up_peak` (lobby->up), `down_peak` (up->lobby), `interfloor`,
  `lunch` (mixed lobby both ways), `sparse`, `burst`. Deterministic per seed,
  sorted by arrival, ids 0..n-1. Unknown pattern raises ValueError.
- `simulate(requests, policy:str, floors:int=20, cars:int=3, capacity:int=8,
  door_ticks:int=2, max_ticks:int=100000) -> dict`
  policies: `fifo`, `nearest`, `scan`, `destination`, `zoned`.
  Unknown policy raises ValueError. Must not mutate input requests.
  Result dict keys (all JSON-serialisable):
  `policy, pattern_requests:int, completed:int, mean_wait:float, p95_wait:float,
  max_wait:int, mean_journey:float, p95_journey:float, stops:int,
  distance:int, makespan:int, jain_wait:float, waits:list[int]`
  wait = pickup_tick - arrival; journey = dropoff_tick - arrival.
  jain_wait = Jain fairness over (1/(1+wait)) or documented equivalent in (0,1].
  Every request eventually completes if max_ticks sufficient; capacity never
  exceeded; a car only picks up at origin, drops at dest.
  Policy semantics (document exact rules in code + SPEC):
  - fifo: oldest waiting call assigned first, cars serve assigned queue in order.
  - nearest: idle/available car takes nearest origin (SSTF-like); known starvation risk.
  - scan: collective control — car keeps direction, serves calls/dropoffs ahead
    in that direction (LOOK: reverse at last call, not building end), direction
    of travel matches call direction for pickups where applicable.
  - destination: at call time assign to car whose committed destinations best
    group with this dest (fewest added stops / same zone), then SCAN within car.
  - zoned: floors split into `cars` contiguous zones; each car serves origins in
    its zone (express: passes other zones without stopping for pickups there),
    overflow rule documented.
- `POLICIES = ("fifo","nearest","scan","destination","zoned")`
- `PATTERNS = ("up_peak","down_peak","interfloor","lunch","sparse","burst")`

## Slice B — SPEC + bench + CLI
- `SPEC.md` RFC-style, explicitly not IETF: model, tick semantics, each policy,
  collective control, destination dispatch, express zones, fairness/starvation,
  mapping to request batching (and where the metaphor breaks), abuse/adversarial
  (call flooding, destination lying, zone gaming), measurement rules, honest limits.
- `bench/bench.py`: runs all patterns x policies, >=5 seeds, writes
  `bench/results.json` with per-cell means (mean_wait, p95, max_wait, journey,
  stops, jain). If core missing: refuse exit 2, never fabricate. Do NOT commit
  results.json generated without the real core; integration generates it.
- `bin/elevator` executable CLI: `demo|bench|sim` ; `sim --pattern P --policy X
  --seed N --requests N` prints JSON metrics; exit 0 ok / 2 usage-or-refusal / 1 error.
- Tests for CLI/bench refusal + SPEC presence. Guard core imports so tests pass
  (skip) before Slice A merges.

## Slice C — demo (`web/index.html`, `web/elevator.js`, root `index.html` redirect)
Self-contained, zero external resources. Elevator shafts visualisation: floors,
cars moving, waiting passengers, policy selector (fifo/nearest/scan/destination/
zoned), pattern selector, live counters (mean wait, max wait, completed) in words,
honest "in-browser simulation" label, loading state, keyboard + reduced-motion.
JS mirrors core rules approximately; label it a mirror, bench numbers authoritative.
Tests: static checks (files exist, no external URLs, labels present).

## Integration (coordinator)
Merge slices only after green CI. Run real benchmark -> bench/results.json,
screenshots/GIF via headless Chromium + ffmpeg (unique port), full README with
real numbers + honest losses, exec-bit fix if API push drops it, fresh-clone
tests, CI green final main, Pages 200.
