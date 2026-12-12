"use strict";
/* Elevator Protocol demo — in-browser simulation.
   A JavaScript mirror of the Python core rules, approximately:
   discrete ticks, one floor per tick, two door ticks, capacity eight,
   wait = pickup tick - arrival tick. Benchmark numbers from the
   Python core are authoritative; this mirror is illustrative. */

var FLOORS = 20, CARS = 3, CAPACITY = 8, DOOR_TICKS = 2, PASSENGERS = 60;
var POLICIES = ["fifo", "nearest", "scan", "destination", "zoned"];
var PATTERNS = ["up_peak", "down_peak", "interfloor", "lunch", "sparse", "burst"];
var POLICY_NOTES = {
  fifo: "<strong>FIFO.</strong> The oldest waiting call is assigned first and each car serves its assigned queue in order. Nobody is skipped, but a car may cross the building for one early passenger while later calls wait beside it.",
  nearest: "<strong>Nearest-first (SSTF).</strong> Each car grabs the closest origin, which keeps mean wait low — and can starve a far floor indefinitely while nearer calls keep arriving. Watch the max wait, not just the mean.",
  scan: "<strong>SCAN / LOOK collective control.</strong> A car keeps its direction, serving pickups and drop-offs ahead of it, and reverses at its last call rather than the end of the building. The classic lift algorithm, and the classic disk scheduler.",
  destination: "<strong>Destination dispatch.</strong> Passengers state their destination at call time and are grouped into the car whose committed destinations already match best, so each car makes fewer, fuller stops. It needs callers who tell the truth.",
  zoned: "<strong>Zoned express.</strong> The building is split into contiguous zones, one car each; a car passes other zones without stopping for pickups there. If its own queue grows past six, overflow spills to the least-loaded car."
};
var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function rng(seed) {
  var a = (seed >>> 0) || 1;
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    var t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function generate(pattern, seed, n) {
  var rand = rng(seed * 2654435761 + pattern.length * 97 + 11);
  var reqs = [], i, origin, dest, arrival;
  function up() { return 1 + Math.floor(rand() * (FLOORS - 1)); }
  for (i = 0; i < n; i++) {
    if (pattern === "up_peak") { origin = 0; dest = up(); arrival = Math.floor(i * 1.6 + rand() * 3); }
    else if (pattern === "down_peak") { origin = up(); dest = 0; arrival = Math.floor(i * 1.6 + rand() * 3); }
    else if (pattern === "lunch") {
      if (rand() < 0.5) { origin = 0; dest = up(); } else { origin = up(); dest = 0; }
      arrival = Math.floor(i * 2 + rand() * 4);
    } else if (pattern === "sparse") {
      origin = Math.floor(rand() * FLOORS);
      do { dest = Math.floor(rand() * FLOORS); } while (dest === origin);
      arrival = Math.floor(i * 9 + rand() * 6);
    } else if (pattern === "burst") {
      origin = Math.floor(rand() * FLOORS);
      do { dest = Math.floor(rand() * FLOORS); } while (dest === origin);
      arrival = Math.floor(rand() * 6) + (i >= n / 2 ? 90 : 0);
    } else { /* interfloor */
      origin = Math.floor(rand() * FLOORS);
      do { dest = Math.floor(rand() * FLOORS); } while (dest === origin);
      arrival = Math.floor(i * 2.4 + rand() * 4);
    }
    reqs.push({ id: i, origin: origin, dest: dest, arrival: arrival,
      state: "future", car: -1, pickup: -1, dropoff: -1 });
  }
  reqs.sort(function (a, b) { return a.arrival - b.arrival || a.id - b.id; });
  reqs.forEach(function (r, idx) { r.id = idx; });
  return reqs;
}

function zoneOf(floor) {
  var size = Math.ceil(FLOORS / CARS);
  return Math.min(CARS - 1, Math.floor(floor / size));
}

var sim = null;

function newSim(policy, pattern, seed) {
  var cars = [], i;
  for (i = 0; i < CARS; i++) {
    cars.push({ id: i, floor: i * 6, dir: 1, doors: 0, onboard: [], queue: [] });
  }
  return { policy: policy, pattern: pattern, seed: seed, tick: 0,
    requests: generate(pattern, seed, PASSENGERS), cars: cars,
    waits: [], completed: 0, done: false };
}

function load(car) { return car.onboard.length + car.queue.length; }

function assign(req, car) {
  req.state = "assigned"; req.car = car.id;
  car.queue.push({ type: "pickup", req: req });
}

function assignWaiting() {
  var waiting = sim.requests.filter(function (r) { return r.state === "waiting"; });
  if (!waiting.length) return;
  var i, j, best, bestScore, score;
  if (sim.policy === "nearest") {
    /* Greedy closest car-origin pairs first: SSTF-like, starvation-prone. */
    var pairs = [];
    waiting.forEach(function (r) {
      sim.cars.forEach(function (c) {
        pairs.push({ r: r, c: c, d: Math.abs(c.floor - r.origin) + load(c) * 2 });
      });
    });
    pairs.sort(function (a, b) { return a.d - b.d || a.r.arrival - b.r.arrival; });
    pairs.forEach(function (p) {
      if (p.r.state === "waiting") assign(p.r, p.c);
    });
    return;
  }
  waiting.sort(function (a, b) { return a.arrival - b.arrival || a.id - b.id; });
  for (i = 0; i < waiting.length; i++) {
    var r = waiting[i];
    if (sim.policy === "zoned") {
      var home = sim.cars[zoneOf(r.origin)];
      if (load(home) <= 6) { assign(r, home); continue; }
      /* Overflow rule: spill to the least-loaded car. */
      best = sim.cars.slice().sort(function (a, b) {
        return load(a) - load(b) || Math.abs(a.floor - r.origin) - Math.abs(b.floor - r.origin);
      })[0];
      assign(r, best); continue;
    }
    best = null; bestScore = Infinity;
    for (j = 0; j < sim.cars.length; j++) {
      var c = sim.cars[j];
      if (sim.policy === "fifo") {
        score = load(c) * 100 + Math.abs(c.floor - r.origin);
      } else if (sim.policy === "destination") {
        var committed = c.onboard.map(function (o) { return o.dest; })
          .concat(c.queue.map(function (q) { return q.req.dest; }));
        var nearestDest = committed.length
          ? Math.min.apply(null, committed.map(function (d) { return Math.abs(d - r.dest); }))
          : 10;
        score = nearestDest * 10 + load(c) * 3 + Math.abs(c.floor - r.origin) * 0.1;
      } else { /* scan: prefer a car already heading past the origin */
        var heading = (r.origin - c.floor) * c.dir >= 0;
        var sameDir = Math.sign(r.dest - r.origin) === c.dir;
        score = (heading ? 0 : 40) + (sameDir ? 0 : 8) +
          Math.abs(c.floor - r.origin) + load(c) * 4;
      }
      if (score < bestScore) { bestScore = score; best = c; }
    }
    assign(r, best);
  }
}

function targets(car) {
  var list = car.onboard.map(function (r) { return { type: "dropoff", req: r, floor: r.dest }; });
  if (car.onboard.length < CAPACITY) {
    list = list.concat(car.queue.map(function (q) {
      return { type: "pickup", req: q.req, floor: q.req.origin };
    }));
  }
  return list;
}

function chooseTarget(car) {
  var list = targets(car);
  if (!list.length) return null;
  if (sim.policy === "fifo") {
    /* Assigned queue in order: earliest pickup unless full, then drop-offs. */
    if (car.onboard.length >= CAPACITY || !car.queue.length) {
      return list.filter(function (t) { return t.type === "dropoff"; })[0] || list[0];
    }
    var first = car.queue[0].req;
    return { type: "pickup", req: first, floor: first.origin };
  }
  if (sim.policy === "nearest") {
    return list.slice().sort(function (a, b) {
      return Math.abs(a.floor - car.floor) - Math.abs(b.floor - car.floor) ||
        (a.type === b.type ? a.req.arrival - b.req.arrival : a.type === "dropoff" ? -1 : 1);
    })[0];
  }
  /* SCAN/LOOK, destination and zoned all sweep: serve ahead, reverse at
     the last call (LOOK), never travelling to the building end empty. */
  var ahead = list.filter(function (t) { return (t.floor - car.floor) * car.dir >= 0; });
  if (!ahead.length) { car.dir = -car.dir; ahead = list; }
  return ahead.slice().sort(function (a, b) {
    return Math.abs(a.floor - car.floor) - Math.abs(b.floor - car.floor) ||
      (a.type === b.type ? 0 : a.type === "dropoff" ? -1 : 1);
  })[0];
}

function exchange(car) {
  /* Doors open at this floor: everyone alighting leaves, then waiting
     assigned passengers board while there is room. */
  car.onboard = car.onboard.filter(function (r) {
    if (r.dest === car.floor) {
      r.state = "done"; r.dropoff = sim.tick; sim.completed++;
      return false;
    }
    return true;
  });
  car.queue = car.queue.filter(function (q) {
    if (q.req.origin === car.floor && car.onboard.length < CAPACITY) {
      q.req.state = "onboard"; q.req.pickup = sim.tick;
      sim.waits.push(sim.tick - q.req.arrival);
      car.onboard.push(q.req);
      return false;
    }
    return true;
  });
}

function stepSim() {
  if (sim.done) return;
  sim.tick++;
  sim.requests.forEach(function (r) {
    if (r.state === "future" && r.arrival <= sim.tick) r.state = "waiting";
  });
  assignWaiting();
  sim.cars.forEach(function (car) {
    if (car.doors > 0) { car.doors--; return; }
    var target = chooseTarget(car);
    if (!target) return;
    if (target.floor === car.floor) {
      car.doors = DOOR_TICKS;
      exchange(car);
      return;
    }
    car.dir = Math.sign(target.floor - car.floor);
    car.floor += car.dir;
    var arrived = targets(car).some(function (t) { return t.floor === car.floor; });
    if (arrived && (sim.policy !== "fifo" ||
        chooseTarget(car).floor === car.floor)) {
      car.doors = DOOR_TICKS;
      exchange(car);
    }
  });
  if (sim.completed >= sim.requests.length) sim.done = true;
}

/* ---------- rendering ---------- */

var els = {};
["policy", "pattern", "seed", "pause", "step", "restart", "status",
 "mean-wait", "max-wait", "completed", "completed-of", "waiting",
 "riding", "tick", "floors", "car-status", "policy-note", "loading", "app"
].forEach(function (id) { els[id] = document.getElementById(id); });

var carEls = [], landingEls = [];

function buildBuilding() {
  els.floors.innerHTML = "";
  landingEls = [];
  for (var f = FLOORS - 1; f >= 0; f--) {
    var row = document.createElement("div");
    row.className = "floor-row";
    var label = document.createElement("span");
    label.className = "floor-label" + (f === 0 ? " lobby" : "");
    label.textContent = f === 0 ? "Lobby 0" : "Floor " + f;
    var landing = document.createElement("span");
    landing.className = "landing";
    row.appendChild(label);
    row.appendChild(landing);
    for (var c = 0; c < CARS; c++) {
      var cell = document.createElement("span");
      cell.className = "shaft-cell";
      row.appendChild(cell);
    }
    els.floors.appendChild(row);
    landingEls[f] = landing;
  }
  var layer = document.createElement("div");
  layer.className = "cars-layer";
  layer.setAttribute("aria-hidden", "true");
  carEls = sim.cars.map(function (car) {
    var el = document.createElement("div");
    el.className = "car";
    layer.appendChild(el);
    return el;
  });
  els.floors.appendChild(layer);
  document.querySelectorAll("[data-zone]").forEach(function (el) {
    var zone = Number(el.getAttribute("data-zone"));
    var size = Math.ceil(FLOORS / CARS);
    var lo = zone * size, hi = Math.min(FLOORS - 1, lo + size - 1);
    el.textContent = "zone floors " + lo + "–" + hi;
  });
}

function directionWord(car) {
  if (car.doors > 0) return "doors open";
  if (!targets(car).length) return "idle, waiting for a call";
  return car.dir > 0 ? "moving up" : "moving down";
}

function render() {
  var waitingByFloor = {}, waiting = 0, riding = 0;
  sim.requests.forEach(function (r) {
    if (r.state === "waiting" || r.state === "assigned") {
      waiting++;
      (waitingByFloor[r.origin] = waitingByFloor[r.origin] || []).push(r);
    } else if (r.state === "onboard") riding++;
  });
  for (var f = 0; f < FLOORS; f++) {
    var here = waitingByFloor[f] || [];
    if (!here.length) { landingEls[f].textContent = ""; continue; }
    var dots = here.map(function (r) {
      return r.dest > r.origin ? "●↑" : "●↓";
    }).join(" ");
    landingEls[f].innerHTML = "";
    var span = document.createElement("span");
    span.className = "pax";
    span.textContent = dots;
    landingEls[f].appendChild(span);
    landingEls[f].appendChild(document.createTextNode(
      " " + here.length + (here.length === 1 ? " waiting" : " waiting") +
      " for floor" + (here.length === 1 ? " " : "s ") +
      here.map(function (r) { return r.dest; }).join(", ")));
  }
  var rowH = 26;
  sim.cars.forEach(function (car, i) {
    var el = carEls[i];
    el.style.top = ((FLOORS - 1 - car.floor) * rowH + 1) + "px";
    /* Shaft columns start after floor label + landing; position by grid
       column using percentage-free offsets measured from the layer. */
    var heads = document.querySelector(".shaft-heads");
    var colW = 104, gap = 10;
    var totalW = els.floors.clientWidth;
    el.style.left = (totalW - (CARS - i) * (colW + gap) + gap) + "px";
    el.className = "car" + (car.doors > 0 ? " doors-open" : "");
    el.innerHTML = "";
    var a = document.createElement("span");
    a.textContent = "#" + (i + 1) + " " +
      (car.doors > 0 ? "▣" : car.dir > 0 ? "↑" : "↓");
    var b = document.createElement("span");
    b.className = "riders";
    b.textContent = car.onboard.length + " aboard";
    el.appendChild(a); el.appendChild(b);
    void heads;
  });
  var mean = sim.waits.length
    ? sim.waits.reduce(function (s, w) { return s + w; }, 0) / sim.waits.length : 0;
  var max = sim.waits.length ? Math.max.apply(null, sim.waits) : 0;
  els["mean-wait"].textContent = mean.toFixed(1);
  els["max-wait"].textContent = String(max);
  els.completed.textContent = String(sim.completed);
  els["completed-of"].textContent = "of " + sim.requests.length + " passengers";
  els.waiting.textContent = String(waiting);
  els.riding.textContent = String(riding);
  els.tick.textContent = String(sim.tick);
  els["car-status"].innerHTML = "";
  sim.cars.forEach(function (car, i) {
    var li = document.createElement("li");
    li.textContent = "Car " + (i + 1) + ": at floor " + car.floor + ", " +
      directionWord(car) + ", " + car.onboard.length +
      (car.onboard.length === 1 ? " rider" : " riders") + " aboard, " +
      car.queue.length + " pickups assigned.";
    els["car-status"].appendChild(li);
  });
  var policyName = els.policy.options[els.policy.selectedIndex].text;
  var patternName = els.pattern.options[els.pattern.selectedIndex].text;
  els.status.textContent = sim.done
    ? "Finished: all " + sim.requests.length + " passengers delivered in " +
      sim.tick + " ticks under " + policyName + " with " + patternName +
      ". Mean wait " + mean.toFixed(1) + " ticks, max wait " + max + " ticks."
    : (running ? "Running" : "Paused") + " — " + policyName + ", " +
      patternName + ", tick " + sim.tick + ": " + waiting +
      " waiting, " + riding + " riding, " + sim.completed + " completed.";
}

/* ---------- controls ---------- */

var running = true, timer = null;
var TICK_MS = reducedMotion ? 900 : 460;

function loop() {
  if (!running) return;
  stepSim();
  render();
  if (sim.done) { running = false; syncPause(); return; }
  timer = setTimeout(loop, TICK_MS);
}
function syncPause() {
  els.pause.textContent = running ? "Pause" : "Resume";
  els.pause.setAttribute("aria-pressed", running ? "false" : "true");
}
function restart() {
  clearTimeout(timer);
  var seed = parseInt(els.seed.value, 10);
  if (isNaN(seed) || seed < 0) seed = 0;
  sim = newSim(els.policy.value, els.pattern.value, seed);
  els["policy-note"].innerHTML = POLICY_NOTES[els.policy.value];
  buildBuilding();
  running = true;
  syncPause();
  render();
  timer = setTimeout(loop, TICK_MS);
}
function togglePause() {
  if (sim.done) { restart(); return; }
  running = !running;
  syncPause();
  clearTimeout(timer);
  render();
  if (running) timer = setTimeout(loop, TICK_MS);
}

els.pause.addEventListener("click", togglePause);
els.step.addEventListener("click", function () {
  running = false; syncPause(); clearTimeout(timer);
  stepSim(); render();
});
els.restart.addEventListener("click", restart);
els.policy.addEventListener("change", restart);
els.pattern.addEventListener("change", restart);
els.seed.addEventListener("change", restart);
window.addEventListener("resize", render);
document.addEventListener("keydown", function (event) {
  var tag = (event.target && event.target.tagName) || "";
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
  var key = event.key.toLowerCase();
  if (key === "p") { event.preventDefault(); togglePause(); }
  else if (key === "s") {
    event.preventDefault();
    running = false; syncPause(); clearTimeout(timer); stepSim(); render();
  } else if (key === "r") { event.preventDefault(); restart(); }
});

/* Loading state gives way to the live simulation. */
restart();
els.loading.hidden = true;
els.app.hidden = false;
render();
