"""Elevator Protocol core: deterministic discrete-tick elevator scheduling.

Model
-----
Floors are ``0 .. floors-1``; floor 0 is the lobby.  A :class:`Request` is a
passenger (in the batching metaphor: a queued request) who appears at
``origin`` at tick ``arrival`` and wants ``dest``.

Tick semantics (exact)
----------------------
Each tick ``t`` (starting at 0), in order:

1. Requests with ``arrival == t`` (or earlier, if never released) become
   waiting and are assigned to a car according to the policy (``nearest``
   defers assignment, see below).
2. Each car, in index order, takes exactly one action:

   * if its doors are open (``door_remaining > 0``), it spends the tick on
     the doors and decrements the counter;
   * else if it can serve its current floor (drop off onboard passengers
     whose ``dest`` is this floor and/or pick up assigned waiting passengers
     whose ``origin`` is this floor, subject to capacity and the policy's
     pickup-eligibility rule), it serves *all* such passengers in that one
     tick, records pickup/drop-off tick ``t``, counts one stop, and opens
     its doors for the next ``door_ticks`` ticks;
   * else it moves one floor toward its current target floor (counting one
     unit of distance), or idles if it has no commitments.

``wait = pickup_tick - arrival`` and ``journey = dropoff_tick - arrival``.
``makespan`` is the tick of the final drop-off (0 if nothing completed).
``waits`` lists waits of completed requests in input order.  Cars start
spread evenly across the building (a single car starts at the lobby);
``zoned`` cars start at the low floor of their zone.

Policies
--------
``fifo``
    Waiting calls are assigned oldest-first, each to the least-loaded car
    (ties: nearest to the origin, then lowest car index).  A car heads for
    the origin of the head of its assigned queue before anything else
    (pickups at that floor batch together, in queue order, up to capacity);
    drop-offs are served opportunistically if the car stops at / passes
    that floor.  If the car is full it heads for its oldest onboard
    passenger's destination instead.  No direction awareness: the fairness
    baseline.

``nearest``
    SSTF-like.  Assignment is deferred: whenever a car has committed load
    (onboard + assigned) below capacity, the globally nearest
    (car, waiting-origin) pair is committed first (ties: oldest call, then
    lowest car index).  A car always heads for its nearest committed stop
    (origin or destination; drop-offs win ties).  Fast on average, but a
    far-away call can be passed over repeatedly while nearer calls keep
    arriving -- the classic starvation risk, visible in ``max_wait``.

``scan``
    Collective control, LOOK variant.  Calls are assigned oldest-first to
    the best car: cars already travelling in the call's direction with the
    origin ahead of them (or idle cars) are preferred, then least loaded,
    then nearest.  A car keeps its direction and serves, in passing order,
    drop-offs ahead of it and pickups ahead whose travel direction matches
    the car's direction.  An opposite-direction pickup ahead is served only
    at the reversal point: the farthest assigned origin in the car's
    direction with no drop-off beyond it.  When nothing eligible lies ahead
    the car reverses (at the last call, not the building end -- LOOK, not
    SCAN-to-the-end).

``destination``
    Destination dispatch.  At call time the passenger is committed to the
    car whose committed destinations (onboard + assigned) best group with
    this destination: a car already stopping at that destination wins
    (fewest added stops), then fewest distinct committed destinations,
    then least loaded, then nearest -- except that a car whose committed
    load has reached capacity is skipped while any car below capacity
    exists, so a same-destination flood fills cars one group at a time
    instead of queueing behind a single car.  Within a car, movement is
    exactly the ``scan`` (LOOK collective) rule.

``zoned``
    Express zones.  Floors are split into ``cars`` contiguous zones
    (zone ``i`` covers ``[i*floors//cars, (i+1)*floors//cars)``).  A call is
    assigned to the car owning its *origin* zone; that car travels express
    through other zones, stopping there only for its own passengers'
    destinations, never for other zones' pickups.  Overflow rule: if the
    zone car already has ``capacity`` or more committed passengers and some
    other car is less loaded than it, the call spills to the least-loaded
    car (this keeps a lobby up-peak, where every origin is in zone 0, from
    idling the rest of the fleet, while unsaturated zones stay pure).
    Within a car, movement is the ``scan``
    rule.  If ``cars > floors`` some zones are empty; those cars only ever
    take overflow.

Fairness
--------
``jain_wait`` is Jain's fairness index over ``x_i = 1 / (1 + wait_i)`` for
completed requests: ``(sum x)^2 / (n * sum x^2)``, in ``(0, 1]``; 1.0 means
everyone waited equally (or nobody completed).  It rewards equal waits, not
short ones -- read it next to ``mean_wait`` and ``max_wait``.

Guarantees: capacity is never exceeded (pickups stop at capacity, drop-offs
at a floor free space before pickups there), a car only picks up at
``origin`` and drops at ``dest``, inputs are never mutated, and every
request completes provided ``max_ticks`` is large enough (each policy always
makes progress toward some committed stop).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

POLICIES = ("fifo", "nearest", "scan", "destination", "zoned")
PATTERNS = ("up_peak", "down_peak", "interfloor", "lunch", "sparse", "burst")


@dataclass(frozen=True)
class Request:
    """One passenger: appears at ``origin`` at tick ``arrival``, wants ``dest``."""

    id: int
    origin: int
    dest: int
    arrival: int

    def __post_init__(self) -> None:
        if self.origin == self.dest:
            raise ValueError("origin and dest must differ")
        if self.origin < 0 or self.dest < 0:
            raise ValueError("floors must be >= 0")
        if self.arrival < 0:
            raise ValueError("arrival must be >= 0")

    @property
    def direction(self) -> int:
        """+1 travelling up, -1 travelling down."""
        return 1 if self.dest > self.origin else -1


def generate(pattern: str, seed: int, n: int, floors: int) -> list[Request]:
    """Deterministically generate ``n`` requests for ``pattern``.

    Sorted by arrival; ids are ``0..n-1`` in arrival order.  Inter-arrival
    gaps (ticks, uniform inclusive): up/down peak 0-2, interfloor 0-4,
    lunch 0-3, sparse 5-15; ``burst`` releases groups of ~10 within 0-2
    ticks, groups 40 ticks apart.
    """
    if pattern not in PATTERNS:
        raise ValueError(f"unknown pattern: {pattern!r}")
    if floors < 2:
        raise ValueError("floors must be >= 2")
    if n < 0:
        raise ValueError("n must be >= 0")
    rng = random.Random(seed)
    raw: list[tuple[int, int, int]] = []  # (arrival, origin, dest)
    arrival = 0
    for i in range(n):
        if pattern == "up_peak":
            arrival += rng.randint(0, 2)
            origin, dest = 0, rng.randint(1, floors - 1)
        elif pattern == "down_peak":
            arrival += rng.randint(0, 2)
            origin, dest = rng.randint(1, floors - 1), 0
        elif pattern == "lunch":
            arrival += rng.randint(0, 3)
            roll = rng.random()
            if roll < 0.45:
                origin, dest = 0, rng.randint(1, floors - 1)
            elif roll < 0.90:
                origin, dest = rng.randint(1, floors - 1), 0
            else:
                origin, dest = _interfloor(rng, floors)
        elif pattern == "sparse":
            arrival += rng.randint(5, 15)
            origin, dest = _interfloor(rng, floors)
        elif pattern == "burst":
            origin, dest = _interfloor(rng, floors)
            raw.append(((i // 10) * 40 + rng.randint(0, 2), origin, dest))
            continue
        else:  # interfloor
            arrival += rng.randint(0, 4)
            origin, dest = _interfloor(rng, floors)
        raw.append((arrival, origin, dest))
    raw.sort(key=lambda item: item[0])  # stable: keeps generation order on ties
    return [
        Request(id=i, origin=origin, dest=dest, arrival=arr)
        for i, (arr, origin, dest) in enumerate(raw)
    ]


def _interfloor(rng: random.Random, floors: int) -> tuple[int, int]:
    origin = rng.randrange(floors)
    dest = rng.randrange(floors - 1)
    if dest >= origin:
        dest += 1
    return origin, dest


class _Car:
    __slots__ = ("index", "floor", "direction", "onboard", "assigned", "door")

    def __init__(self, index: int, floor: int) -> None:
        self.index = index
        self.floor = floor
        self.direction = 0  # -1, 0 (idle), +1
        self.onboard: list[Request] = []  # pickup order
        self.assigned: list[Request] = []  # assignment order (waiting)
        self.door = 0

    @property
    def load(self) -> int:
        return len(self.onboard) + len(self.assigned)


def _zone_bounds(zone: int, floors: int, cars: int) -> tuple[int, int]:
    return zone * floors // cars, (zone + 1) * floors // cars


def _zone_of(floor: int, floors: int, cars: int) -> int:
    for zone in range(cars):
        lo, hi = _zone_bounds(zone, floors, cars)
        if lo <= floor < hi:
            return zone
    return cars - 1  # unreachable for valid floors


def simulate(
    requests,
    policy: str,
    floors: int = 20,
    cars: int = 3,
    capacity: int = 8,
    door_ticks: int = 2,
    max_ticks: int = 100000,
) -> dict:
    """Run one deterministic simulation; see module docstring for semantics."""
    if policy not in POLICIES:
        raise ValueError(f"unknown policy: {policy!r}")
    if floors < 2:
        raise ValueError("floors must be >= 2")
    if cars < 1:
        raise ValueError("cars must be >= 1")
    if capacity < 1:
        raise ValueError("capacity must be >= 1")
    if door_ticks < 0:
        raise ValueError("door_ticks must be >= 0")
    if max_ticks < 1:
        raise ValueError("max_ticks must be >= 1")
    reqs = list(requests)  # copy: never mutate the caller's list or requests
    if len({r.id for r in reqs}) != len(reqs):
        raise ValueError("request ids must be unique")
    for req in reqs:
        if not (0 <= req.origin < floors and 0 <= req.dest < floors):
            raise ValueError(f"request {req.id} floor out of range 0..{floors - 1}")

    fleet: list[_Car] = []
    for i in range(cars):
        if policy == "zoned":
            start = _zone_bounds(i, floors, cars)[0]
        elif cars == 1:
            start = 0
        else:
            start = round(i * (floors - 1) / (cars - 1))
        fleet.append(_Car(i, start))

    pending = sorted(reqs, key=lambda r: (r.arrival, r.id))
    next_release = 0
    unassigned: list[Request] = []  # released, waiting for a car (nearest)
    pickup_tick: dict[int, int] = {}
    dropoff_tick: dict[int, int] = {}
    stops = 0
    distance = 0
    makespan = 0

    def assign(req: Request) -> None:
        if policy == "fifo":
            car = min(fleet, key=lambda c: (c.load, abs(c.floor - req.origin), c.index))
        elif policy == "scan":
            def scan_key(c: _Car):
                suitable = c.direction == 0 or (
                    c.direction == req.direction
                    and (req.origin - c.floor) * c.direction >= 0
                )
                return (0 if suitable else 1, c.load, abs(c.floor - req.origin), c.index)

            car = min(fleet, key=scan_key)
        elif policy == "destination":
            def dest_key(c: _Car):
                committed = {r.dest for r in c.onboard} | {r.dest for r in c.assigned}
                return (
                    1 if c.load >= capacity else 0,
                    0 if req.dest in committed else 1,
                    len(committed),
                    c.load,
                    abs(c.floor - req.origin),
                    c.index,
                )

            car = min(fleet, key=dest_key)
        elif policy == "zoned":
            zone_car = fleet[_zone_of(req.origin, floors, cars)]
            if zone_car.load < capacity:
                car = zone_car
            else:
                least = min(
                    fleet, key=lambda c: (c.load, abs(c.floor - req.origin), c.index)
                )
                car = least if least.load < zone_car.load else zone_car
        else:  # nearest never assigns here
            raise AssertionError(policy)
        car.assigned.append(req)

    def assign_nearest() -> None:
        while unassigned:
            best = None  # (distance, arrival, id, car index, car, req)
            for car in fleet:
                if car.load >= capacity:
                    continue
                for req in unassigned:
                    key = (abs(car.floor - req.origin), req.arrival, req.id, car.index)
                    if best is None or key < best[0]:
                        best = (key, car, req)
            if best is None:
                return
            _, car, req = best
            unassigned.remove(req)
            car.assigned.append(req)

    # -- per-policy stop eligibility / targeting ---------------------------

    def scan_pickup_eligible(car: _Car, req: Request) -> bool:
        """Collective-control pickup rule at the car's current floor."""
        if car.direction == 0 or req.direction == car.direction:
            return True
        # Reversal point: farthest assigned origin in the travel direction
        # and no drop-off beyond it.
        origins = [r.origin for r in car.assigned]
        extreme = max(origins) if car.direction > 0 else min(origins)
        if req.origin != extreme:
            return False
        return all((r.dest - req.origin) * car.direction <= 0 for r in car.onboard)

    def servable_pickups(car: _Car, space: int) -> list[Request]:
        """Assigned passengers at this floor the car may board now, in order."""
        here = [r for r in car.assigned if r.origin == car.floor]
        if policy == "fifo":
            if not car.assigned or car.floor != car.assigned[0].origin:
                return []
            eligible = here
        elif policy == "nearest":
            eligible = here
        else:  # scan / destination / zoned
            eligible = [r for r in here if scan_pickup_eligible(car, r)]
        return eligible[:space]

    def scan_target(car: _Car) -> int | None:
        candidates: list[tuple[int, int, Request]] = []  # (floor, 0=drop 1=pick, req)
        candidates += [(r.dest, 0, r) for r in car.onboard]
        if len(car.onboard) < capacity:
            candidates += [(r.origin, 1, r) for r in car.assigned]
        if not candidates:
            return None
        if car.direction == 0:
            floor, _, _ = min(
                candidates,
                key=lambda c: (abs(c[0] - car.floor), c[1], c[2].arrival, c[2].id),
            )
            return floor
        for direction in (car.direction, -car.direction):
            eligible = []
            for floor, kind, req in candidates:
                ahead = (floor - car.floor) * direction
                if ahead <= 0:
                    continue
                if kind == 0 or req.direction == direction:
                    eligible.append((floor, kind, req))
                else:
                    # Opposite-direction pickup: only the reversal point.
                    origins = [r.origin for r in car.assigned]
                    extreme = max(origins) if direction > 0 else min(origins)
                    if floor == extreme and all(
                        (r.dest - floor) * direction <= 0 for r in car.onboard
                    ):
                        eligible.append((floor, kind, req))
            if eligible:
                car.direction = direction
                floor, _, _ = min(
                    eligible,
                    key=lambda c: (abs(c[0] - car.floor), c[1], c[2].arrival, c[2].id),
                )
                return floor
        # Only commitments are at the current floor but not servable this
        # tick cannot happen (reversal rule makes them servable); fall back
        # to nearest candidate so the car never wedges.
        floor, _, _ = min(candidates, key=lambda c: abs(c[0] - car.floor))
        return floor

    def target_floor(car: _Car) -> int | None:
        if policy == "fifo":
            if car.assigned and len(car.onboard) < capacity:
                return car.assigned[0].origin
            if car.onboard:
                return car.onboard[0].dest
            if car.assigned:
                return car.assigned[0].origin
            return None
        if policy == "nearest":
            candidates = [(r.dest, 0, r) for r in car.onboard]
            if len(car.onboard) < capacity:
                candidates += [(r.origin, 1, r) for r in car.assigned]
            if not candidates:
                return None
            floor, _, _ = min(
                candidates,
                key=lambda c: (abs(c[0] - car.floor), c[1], c[2].arrival, c[2].id),
            )
            return floor
        return scan_target(car)

    # -- main loop ----------------------------------------------------------

    tick = 0
    while len(dropoff_tick) < len(reqs) and tick <= max_ticks:
        while next_release < len(pending) and pending[next_release].arrival <= tick:
            req = pending[next_release]
            next_release += 1
            if policy == "nearest":
                unassigned.append(req)
            else:
                assign(req)
        if policy == "nearest":
            assign_nearest()

        for car in fleet:
            if car.door > 0:
                car.door -= 1
                continue
            dropoffs = [r for r in car.onboard if r.dest == car.floor]
            space = capacity - (len(car.onboard) - len(dropoffs))
            pickups = servable_pickups(car, space)
            # FIFO serves drop-offs opportunistically; other policies only
            # stop where they have business -- a drop-off at this floor is
            # always business.  (A scan car passing an opposite-direction
            # pickup floor with no drop-off simply does not stop.)
            if dropoffs or pickups:
                for req in dropoffs:
                    car.onboard.remove(req)
                    dropoff_tick[req.id] = tick
                    makespan = max(makespan, tick)
                for req in pickups:
                    car.assigned.remove(req)
                    car.onboard.append(req)
                    pickup_tick[req.id] = tick
                stops += 1
                car.door = door_ticks
                continue
            target = target_floor(car)
            if target is None or target == car.floor:
                if target is None:
                    car.direction = 0
                continue
            step = 1 if target > car.floor else -1
            car.direction = step
            car.floor += step
            distance += 1
        tick += 1

    waits: list[int] = []
    journeys: list[int] = []
    for req in reqs:  # input order
        if req.id in dropoff_tick:
            waits.append(pickup_tick[req.id] - req.arrival)
            journeys.append(dropoff_tick[req.id] - req.arrival)

    def mean(values: list[int]) -> float:
        return float(sum(values) / len(values)) if values else 0.0

    def p95(values: list[int]) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        return float(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)])

    if waits:
        xs = [1.0 / (1.0 + w) for w in waits]
        jain = float(sum(xs) ** 2 / (len(xs) * sum(x * x for x in xs)))
    else:
        jain = 1.0

    return {
        "policy": policy,
        "pattern_requests": len(reqs),
        "completed": len(waits),
        "mean_wait": mean(waits),
        "p95_wait": p95(waits),
        "max_wait": int(max(waits)) if waits else 0,
        "mean_journey": mean(journeys),
        "p95_journey": p95(journeys),
        "stops": int(stops),
        "distance": int(distance),
        "makespan": int(makespan),
        "jain_wait": jain,
        "waits": [int(w) for w in waits],
    }
