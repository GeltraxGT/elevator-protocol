# Elevator Protocol — Specification

Status: experimental simulation specification.
This document is RFC-style in structure only. It is **not an IETF RFC**, not an
Internet Standard, and not affiliated with or endorsed by the IETF. The words
MUST, SHOULD, and MAY below describe this simulation's contract, nothing more.

## 1. Introduction

Elevator Protocol treats request batching as elevator scheduling. A request is
a passenger: it appears at an origin floor (a source shard, queue, or tenant),
wants to reach a destination floor (a target shard, service, or batch sink),
and waits for a worker "car" that sweeps past, picks up several compatible
requests, and drops them off along the way.

The point of the exercise is the trade-off elevator engineers already know:
minimising *mean* wait is easy if you are willing to starve somebody. The
headline comparison is therefore mean wait **against** fairness — maximum
wait, tail wait (p95), and a Jain fairness index — across five dispatch
policies and six traffic patterns, measured in a deterministic discrete-tick
simulation.

This is a simulation and teaching model. It is not a production scheduler,
not a lift controller, and must never be wired to real elevator hardware.

## 2. Model

### 2.1 Entities

- **Floor**: an integer in `[0, floors)`. Floor 0 is the lobby. Floors are a
  one-dimensional, totally ordered space; distance is `abs(a - b)`.
- **Request** (`elevator.core.Request`): `id:int`, `origin:int`, `dest:int`,
  `arrival:int`, with `origin != dest`. Its *direction* is `+1` when
  `dest > origin` and `-1` otherwise.
- **Car**: a worker with a current floor, a travel direction (or idle), a
  capacity (`capacity` passengers, default 8), and a set of committed stops
  (pickups and drop-offs). A car MUST never exceed capacity, MUST only pick a
  request up at its origin, and MUST only drop it at its destination.
- **Building**: `floors` floors (default 20) served by `cars` cars
  (default 3).

### 2.2 Tick semantics

Time is discrete. One tick is the unit in which a car moves at most one floor.
At each tick, in order:

1. Requests whose `arrival` equals the current tick become visible (they are
   "waiting"). A request MUST NOT be picked up before its arrival tick.
2. The dispatch policy assigns waiting requests to cars and/or reorders each
   car's committed stops, according to the rules in §4.
3. Each car either dwells (doors open, `door_ticks` ticks per stop, default 2),
   moves one floor toward its next committed stop, or idles.
4. A car arriving at a floor with committed stops there opens its doors for
   `door_ticks`; drop-offs at that floor complete, then pickups at that floor
   board subject to remaining capacity. Boarding/alighting during one door
   opening counts as one *stop*.

Derived quantities per request:

- `wait = pickup_tick - arrival`
- `journey = dropoff_tick - arrival` (so `journey >= wait`, always)

A run ends when every request is dropped off, or when `max_ticks`
(default 100000) is exhausted. With a sufficient `max_ticks`, every request
MUST eventually complete under every policy in §4 — including `nearest`,
whose starvation risk (§5) is a long tail, not literal non-termination, in a
finite request set. The simulation is deterministic: the same requests,
policy, and parameters MUST produce identical results on every run and
platform. `simulate` MUST NOT mutate its input requests.

### 2.3 Traffic patterns

`generate(pattern, seed, n, floors)` produces `n` requests, ids `0..n-1`,
sorted by arrival, deterministic per seed. Unknown patterns raise
`ValueError`. The six patterns are the standard elevator-traffic archetypes:

| Pattern      | Shape                                                        |
|--------------|--------------------------------------------------------------|
| `up_peak`    | Morning rush: most origins at the lobby, destinations up.    |
| `down_peak`  | Evening rush: origins up, most destinations at the lobby.    |
| `interfloor` | Origins and destinations spread over all floors.             |
| `lunch`      | Mixed lobby traffic in both directions plus interfloor.      |
| `sparse`     | Few requests, long gaps: cars mostly idle.                   |
| `burst`      | Requests arrive in tight clusters separated by quiet gaps.   |

Patterns differ in arrival spacing as well as origin/destination mix; the
exact distributions are defined by the core implementation and are part of
the measured system, so benchmark reports MUST name the pattern, seed set,
and request count (§8).

## 3. Result metrics

`simulate(requests, policy, floors=20, cars=3, capacity=8, door_ticks=2,
max_ticks=100000)` returns a JSON-serialisable dict:

| Key                | Meaning                                                        |
|--------------------|----------------------------------------------------------------|
| `policy`           | The policy name run.                                           |
| `pattern_requests` | Number of requests submitted.                                  |
| `completed`        | Number dropped off before `max_ticks`.                         |
| `mean_wait`        | Mean of `wait` over completed requests.                        |
| `p95_wait`         | 95th percentile of `wait`.                                     |
| `max_wait`         | Worst single `wait` — the starvation headline.                 |
| `mean_journey`     | Mean of `journey`.                                             |
| `p95_journey`      | 95th percentile of `journey`.                                  |
| `stops`            | Total door openings across all cars.                           |
| `distance`         | Total floors travelled across all cars.                        |
| `makespan`         | Tick at which the last drop-off completed.                     |
| `jain_wait`        | Jain fairness index over `1/(1+wait)`, in `(0, 1]`.           |
| `waits`            | Per-request waits, in request order.                           |

`jain_wait` uses the transform `x_i = 1/(1+wait_i)` so that shorter waits
score higher and a zero wait is finite: `jain = (Σx)² / (n · Σx²)`. It is
1.0 when all waits are equal and falls toward `1/n` as one request absorbs
all the waiting. It complements, and never replaces, `max_wait`: Jain can
look healthy while one passenger waits an age, which is exactly why both are
reported.

## 4. Dispatch policies

`POLICIES = ("fifo", "nearest", "scan", "destination", "zoned")`. Unknown
policies raise `ValueError`. The exact tie-breaking rules are defined in the
core code; this section fixes the semantics each policy MUST honour.

### 4.1 `fifo` — first in, first out

The oldest waiting call is assigned first, and each car serves its assigned
queue strictly in assignment order. FIFO makes no attempt to batch by
direction or destination: a car may cross the building for one passenger
while passing floors where others wait. Its virtue is a fairness floor —
no request can be overtaken indefinitely, because assignment order is
arrival order. It is the baseline every smarter policy must beat on mean
wait without losing too much on `max_wait`.

### 4.2 `nearest` — nearest-first (SSTF)

An available car takes the waiting call whose origin is nearest to the car's
current floor (shortest-seek-time-first, borrowed from disk scheduling).
This minimises empty travel locally and usually posts a good mean wait under
light, spread-out load. Its known failure is starvation: under sustained
traffic near a car's position, a distant call can be passed over again and
again as closer calls keep arriving. In a finite run it still completes;
its `max_wait` and `p95_wait` are where the damage shows. Any production
descendant of this policy needs an ageing term (effective priority grows
with wait); this simulation deliberately omits ageing so the failure is
measurable rather than assumed.

### 4.3 `scan` — collective control (SCAN / LOOK)

Collective control is the classic elevator algorithm. A car keeps a travel
direction and, while moving, serves every committed stop ahead of it in
that direction: drop-offs for passengers aboard, and pickups whose call
direction matches the car's direction of travel (a passenger wanting to go
down is not collected by a car sweeping up past their floor, because that
car is committed upward). When no committed stop remains ahead, the car
reverses — LOOK semantics: it reverses at the last call in its direction,
not at the building's end (that end-to-end variant is SCAN proper; this
simulation implements LOOK and says so).

Collective control batches naturally: one sweep collects everyone travelling
the same way. Its fairness property is structural — a waiting call is
served on the next sweep in its direction, so wait is bounded by roughly a
round trip rather than by other passengers' luck. Its cost is the sweep
itself: a lone passenger may ride past their destination's neighbourhood
while the car finishes its committed direction, and under one-directional
peak traffic cars return empty.

### 4.4 `destination` — destination dispatch

In destination dispatch the passenger declares their destination *at call
time* (in a real building, at a lobby kiosk; here, the request's `dest` is
known to the dispatcher from arrival). The dispatcher assigns the call to
the car whose already-committed destinations best group with this one —
operationally, the car for which adding this request adds the fewest new
stops, preferring a car already stopping at or near the destination floor
or serving the same zone. Within a car, stops are then served with the
collective-control sweep of §4.3.

Grouping by destination cuts stops per journey: a car full of passengers
bound for the same few floors opens its doors fewer times and travels less.
The costs are real and must be reported, not hidden: assignment is a
commitment made with partial information, a car chosen for grouping may be
far from the origin (wait can rise even as journey falls), and the policy
depends on destinations being known and truthful at call time (§7).

### 4.5 `zoned` — zoned express

Floors are split into `cars` contiguous zones. Each car serves pickups whose
*origin* lies in its own zone; it may travel through other zones to deliver
passengers, but it passes them express — it MUST NOT stop for pickups
outside its zone. (Drop-offs are always served wherever they fall; a
passenger is never refused delivery because their destination is in another
car's zone.) The overflow rule — what happens when one zone's car is
saturated while others idle, e.g. a lobby-heavy `up_peak` where every origin
is in the lowest zone — MUST be documented in the core code; the honest
options are strict zoning (overflow waits; the imbalance is the measurement)
or a stated borrowing rule (an idle car may take the oldest overflow call).
Whichever rule is implemented, benchmark commentary MUST name it, because
zoned results under peak traffic are meaningless without it.

Zoning bounds each car's territory, which caps sweep length and makes waits
predictable inside a zone. It wastes capacity when traffic is uneven across
zones, and it is the policy most sensitive to where zone boundaries are
drawn relative to hot floors.

## 5. Fairness and starvation

Fairness here is about the distribution of `wait`, not its mean. Three
numbers, read together:

- `max_wait` — the single worst-off passenger. If a policy wins the mean by
  abandoning one request, this is where it confesses.
- `p95_wait` — the tail experienced by the unluckiest 5%, robust to one
  outlier.
- `jain_wait` (§3) — overall equality of `1/(1+wait)`.

Expected qualitative behaviour, to be confirmed or refuted by the benchmark
(§8) rather than asserted: `fifo` bounds overtaking but wastes travel;
`nearest` wins or nearly wins mean wait in light traffic and posts the worst
`max_wait` under sustained load (starvation); `scan` trades a little mean
wait for a structurally bounded tail; `destination` cuts stops and journey
time, with wait depending on grouping quality; `zoned` is predictable inside
zones and brittle when traffic concentrates in one zone. A result that
contradicts these expectations is a finding, not an error — provided the
measurement rules of §8 were followed.

Starvation in this finite simulation means an extreme tail, not
non-completion. In an open system (requests arriving forever) `nearest`
without ageing can starve a request indefinitely; the SPEC records that as
a known limit of the policy, and the finite-run `max_wait` is its measurable
shadow.

## 6. Mapping to request batching — and where the metaphor breaks

| Elevator                     | Request batching analogue                                  |
|------------------------------|------------------------------------------------------------|
| Passenger                    | A request / job / message.                                 |
| Origin floor                 | Source shard, queue, tenant, or key range.                 |
| Destination floor            | Target shard, service, table, or batch sink.               |
| Car                          | A worker / connection / batching dispatcher.               |
| Capacity                     | Max batch size.                                            |
| Door ticks                   | Per-batch fixed cost: flush, fsync, round trip, handshake. |
| Sweep (collective control)   | Draining a key range in order, serving all pending keys.   |
| Destination dispatch         | Grouping by target at enqueue time (partition-aware batching). |
| Express zone                 | Shard-affinity workers that skip other shards' queues.     |
| Wait                         | Queueing latency before service starts.                    |
| Journey                      | End-to-end latency including service.                      |
| Starvation                   | A cold shard / small tenant never making the batch.        |

The mapping is genuinely useful for one insight: batching policies are
scheduling policies, and "batch as much as possible" (nearest / greedy
grouping) silently trades tail latency and fairness for throughput, exactly
as it does in a lift shaft. Collective control's bounded-sweep fairness and
destination grouping's stop reduction both transfer.

Where the metaphor breaks, and conclusions MUST NOT be carried across:

- **Requests can be copied, split, and merged; passengers cannot.** A batch
  can be repartitioned mid-flight; a passenger cannot be half-delivered.
- **Floors are one-dimensional and totally ordered.** Real key spaces,
  tenants, and targets are not; "distance" between shards is usually
  undefined or a graph, so SCAN's sweep has no automatic analogue.
- **A car is in one place; a worker often is not.** Stateless workers can
  serve any queue instantly (no travel), which deletes the very cost this
  model optimises. The metaphor fits stateful, affinity-bound, or
  connection-bound workers best.
- **Passengers board once and ride; requests retry, time out, and
  duplicate.** There is no idempotency, deadline, or cancellation in the
  shaft.
- **Door time is uniform here.** Real per-batch costs vary with batch size
  and content; capacity here is a count, not bytes or compute.
- **Nobody games a lift for long** — see §7 for why requesters might.

## 7. Abuse and adversarial behaviour

The simulation assumes cooperative passengers. A real deployment of any of
these policies as a batching scheduler must consider:

- **Call flooding**: one origin floods calls to monopolise cars. Under
  `fifo` it delays everyone behind it; under `nearest` a flood near a car
  can starve distant origins outright. Mitigations (outside this
  simulation): per-origin quotas, fair queueing, admission control.
- **Destination lying**: under `destination`, declaring a popular
  destination gets a request grouped into a fast, frequently-served car;
  the true destination is revealed only after pickup. Mitigations: verify
  destination at pickup and re-queue liars, or charge for added stops.
- **Zone gaming**: under `zoned`, originating from a quiet zone (spoofed
  source shard/tenant) buys a dedicated car. Mitigations: authenticate
  origin; make zone assignment follow verified identity, not claims.
- **Direction spoofing**: under collective control, calling "up" while
  wanting "down" boards a sweeping car earlier at others' expense.
- **Capacity hogging**: requests that occupy a whole car (huge payloads
  counted as one passenger) break the capacity model; count bytes, not
  requests, where payloads vary.

None of these attacks are simulated; they are recorded so that benchmark
wins are not read as deployment readiness.

## 8. Measurement rules

- The benchmark (`bench/bench.py`) runs **every pattern × every policy**
  over **at least 5 seeds** and writes `bench/results.json` with per-cell
  means across seeds: `mean_wait`, `p95_wait`, `max_wait`, `mean_journey`,
  `p95_journey`, `stops`, `distance`, `makespan`, `jain_wait`, and
  `completed`, plus the full configuration (seeds, request count, floors,
  cars, capacity) needed to reproduce the run.
- Same seed, same pattern ⇒ identical request set for every policy. Policies
  are compared on identical traffic, never on separately drawn traffic.
- Results MUST be generated by running the real core. If the core is
  missing, the benchmark and CLI MUST refuse (exit 2) rather than fabricate,
  estimate, or replay canned numbers. A `results.json` not produced by the
  real core MUST NOT be committed.
- Report losses with wins: if a policy loses on `max_wait` while winning the
  mean, both numbers appear. Cherry-picking seeds, patterns, or metrics is
  prohibited; the seed set is fixed in the results file.
- The in-browser demo is a labelled mirror of these rules for visualisation;
  benchmark numbers from the Python core are authoritative where they differ.

## 9. Honest limits

- Discrete ticks, unit speed, uniform door time, no acceleration, no
  passenger walking time, no breakdowns, no express/lobby architecture
  beyond §4.5. Real lift traffic engineering is far richer.
- Finite request sets: starvation appears as tail latency, not the
  indefinite starvation an open system could produce (§5).
- One-dimensional floors and count-based capacity (§6).
- Policies are the textbook forms without ageing, prediction, or learning;
  modern destination-dispatch systems optimise globally and would beat all
  five here. The comparison is between named simple policies, not against
  the state of the art.
- Numbers are simulation outputs for the stated patterns and parameters.
  They support claims about *these policies in this model*, not about any
  real building or production scheduler.

## 10. CLI

`bin/elevator` provides `demo`, `bench`, and `sim`:

- `sim --pattern P --policy X --seed N --requests N` prints JSON metrics for
  one run (the §3 dict).
- `bench` runs §8's benchmark and writes `bench/results.json`.
- `demo` prints a small human-readable comparison across policies.
- Exit codes: `0` success; `2` usage error or refusal (including a missing
  core); `1` runtime error.
