# Elevator Protocol

Request batching as elevator scheduling. Requests are passengers: an origin
floor is a source queue, a destination is the target, and each worker car
sweeps the building batching whoever is going its way. Five dispatch policies
— FIFO, nearest-first, SCAN/LOOK collective control, destination dispatch and
zoned express — measured on fairness (worst wait) against mean wait.

**Live demo:** https://geltraxgt.github.io/elevator-protocol/ ·
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not IETF)

![Demo](docs/screenshots/demo.png)
![Cars sweeping the up peak](docs/screenshots/sweep.gif)

## Benchmark (real run, `bench/results.json`)

120 requests, 20 floors, 3 cars, capacity 8, seeds 1–5, identical traffic per
policy. Cells are **mean wait / mean of max wait**, in ticks
(1 tick = 1 floor of travel; doors 2 ticks).

| pattern | fifo | nearest | scan | destination | zoned |
|---|---:|---:|---:|---:|---:|
| up_peak | 180.4 / 512 | 71.5 / 167 | 80.0 / 183 | 70.2 / 169 | 75.5 / 183 |
| down_peak | 82.6 / 197 | 53.2 / 172 | 62.9 / 194 | 72.7 / 209 | 66.4 / 193 |
| interfloor | 67.0 / 175 | 25.2 / 136 | 28.4 / 124 | 38.5 / 123 | 38.0 / 110 |
| lunch | 53.3 / 144 | 26.9 / 128 | 35.6 / 152 | 38.5 / 162 | 38.1 / 144 |
| sparse | 4.8 / 18 | 4.7 / 43 | 5.5 / 27 | 5.2 / 23 | 11.0 / 44 |
| burst | 23.9 / 77 | 10.8 / 63 | 18.5 / 58 | 23.6 / 61 | 22.4 / 60 |

## Honest reading

- **FIFO is catastrophic under load, not fair.** Up-peak mean wait 180.4 ticks
  vs destination dispatch 70.2 — serving calls strictly in arrival order makes
  cars criss-cross the building half-empty. Arrival order is not fairness when
  it triples everyone's wait.
- **Nearest-first wins the mean almost everywhere** (interfloor 25.2, lunch
  26.9, burst 10.8) — greedy SSTF is hard to beat on average in this model.
  Its cost shows in the tail under some patterns (sparse max 43 vs scan 27):
  a far call can keep losing to nearer ones. Starvation is a tail risk, not
  visible in the mean.
- **Destination dispatch wins exactly where it should**: the lobby up-peak
  (mean 70.2, fewest stops — 95 vs fifo 182 in the full results), because
  grouping by destination at call time fills cars with compatible riders. It
  loses down-peak (72.7 vs nearest 53.2) where everyone shares one destination
  and grouping buys nothing, and it needs destinations known and truthful at
  call time.
- **SCAN/LOOK is the steady collective compromise**: never the mean winner,
  rarely far off, with a bounded sweep — every call is reached within a
  direction reversal. Interfloor max wait 124 vs nearest 136.
- **Zoned express is pattern-sensitive.** Best interfloor worst-wait (110) —
  bounded territory bounds the sweep — but worst under sparse traffic
  (mean 11.0 vs nearest 4.7): zone cars sit idle in the wrong territory while
  a lone call waits for its own car. The implemented overflow rule (spill to
  least-loaded car once the zone car has ≥ capacity committed) keeps the
  lobby peak from idling the fleet; without it zoned up-peak would collapse.
- Jain fairness over `1/(1+wait)` is low everywhere (~0.13–0.20 in the full
  results): waits are inherently unequal when arrivals bunch — read it next
  to mean and max, never alone.

## Where the metaphor breaks

Requests can be copied, split, retried and reordered in ways passengers
cannot; floors are one-dimensional while shard/queue space is not; workers
are often stateless where cars carry riders; door cost here is uniform while
batch setup cost rarely is. SPEC.md §6–§8 covers the mapping, abuse
(call flooding, destination lying, zone gaming) and limits in full.

## Run it

```bash
./bin/elevator demo
./bin/elevator sim --pattern up_peak --policy destination --seed 7 --requests 120
python3 bench/bench.py        # rewrites bench/results.json from the real core
python3 -m unittest discover -s tests -v
```

Python stdlib only. The demo is an in-browser simulation — a JavaScript mirror
of the core rules, approximately; benchmark numbers above are authoritative.

## Limits

Simulation only: discrete ticks, uniform speed/door cost, no acceleration,
no breakdowns, no passenger behaviour (no balking, no wrong-floor presses),
synthetic traffic patterns chosen for legibility, parameters not fitted to
any real building or workload. Numbers measure the policies in this model,
not a production scheduler.

MIT.
