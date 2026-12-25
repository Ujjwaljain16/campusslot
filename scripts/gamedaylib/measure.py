"""The load, what was observed under it, and how that is judged. Nothing here needs a cluster."""

import http.client
import json
import threading
import time
import urllib.parse
from dataclasses import dataclass, field

import writeprobe  # the same slots and the same checks as the write probe of the database drills

SLOW_MS = 250  # the latency objective of docs/engineering/slo.md


@dataclass
class Hypothesis:
    """What should be true after the failure. A limit that is None is not judged."""

    max_failed_pct: float | None = None  # of the reads, in percent
    max_outage_s: float | None = None  # the longest time without one answered read
    max_slow_pct: float | None = None  # of the answered reads, slower than SLOW_MS
    max_lost_writes: int | None = None  # acknowledged writes that are gone afterwards
    max_recovery_s: float | None = None  # from the injection to the recovered state
    max_backend_restarts: int | None = None  # restarts of the backend containers during the scenario


@dataclass
class Observed:
    reads: int = 0
    failed: int = 0
    slow: int = 0
    outage_s: float = 0.0
    writes_acknowledged: int = 0
    writes_failed: int = 0
    lost_writes: int | None = None
    recovery_s: float | None = None
    backend_restarts: int | None = None
    first_alert_s: float | None = None
    alerts: list[str] = field(default_factory=list)
    aborted: str = ""
    note: str = ""

    @property
    def failed_pct(self) -> float:
        return 100 * self.failed / self.reads if self.reads else 0.0

    @property
    def slow_pct(self) -> float:
        answered = self.reads - self.failed
        return 100 * self.slow / answered if answered else 0.0


def longest_gap(successes: list[float], start: float, end: float) -> float:
    """The longest stretch of the window in which no read was answered, from the times of the answered ones."""
    marks = [start] + sorted(t for t in successes if start <= t <= end) + [end]
    return max((b - a for a, b in zip(marks, marks[1:])), default=0.0)


def evaluate(h: Hypothesis, o: Observed) -> list[tuple[str, bool, str]]:
    """One line per number that the hypothesis speaks about: (what, held, the numbers)."""
    checks: list[tuple[str, bool, str]] = []

    def judge(what, limit, value, unit, ok=None):
        if limit is None:
            return
        held = (value is not None and value <= limit) if ok is None else ok
        shown = "not measured" if value is None else f"{value:.1f}{unit}" if isinstance(value, float) else f"{value}{unit}"
        checks.append((what, held, f"{shown}, limit {limit}{unit}"))

    judge("failed reads", h.max_failed_pct, o.failed_pct, " %")
    judge("longest time without an answer", h.max_outage_s, o.outage_s, " s")
    judge("slow answers", h.max_slow_pct, o.slow_pct, " %")
    judge("acknowledged writes lost", h.max_lost_writes, o.lost_writes, "")
    judge("time to recover", h.max_recovery_s, o.recovery_s, " s")
    judge("restarts of the backend", h.max_backend_restarts, o.backend_restarts, "")
    if o.aborted:
        checks.append(("the scenario ran to its end", False, o.aborted))
    return checks


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[int(p * (len(ordered) - 1))] if ordered else 0.0


class Load:
    def __init__(self, base: str, read_rate: float = 10, write_rate: float = 3, first_slot: int = 0):
        self.base = base
        self.read_interval = 1 / read_rate
        self.write_interval = 1 / write_rate if write_rate else 0
        self.slot = first_slot
        self.stop_event = threading.Event()
        self.t0 = time.perf_counter()
        self.reads: list[tuple[float, bool, float]] = []  # (time, answered, milliseconds)
        self.acknowledged: list[int] = []
        self.write_failures = 0
        self._lock = threading.Lock()
        self._threads = [threading.Thread(target=self._reader, daemon=True)]
        if self.write_interval:
            self._threads.append(threading.Thread(target=self._writer, daemon=True))

    def now(self) -> float:
        return time.perf_counter() - self.t0

    def start(self) -> None:
        self.t0 = time.perf_counter()
        for t in self._threads:
            t.start()

    def _connect(self) -> http.client.HTTPConnection:
        parts = urllib.parse.urlsplit(self.base)
        return http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=3)

    def _reader(self) -> None:
        conn = self._connect()
        nxt = time.perf_counter()
        while not self.stop_event.is_set():
            began = time.perf_counter()
            ok = False
            try:
                conn.request("GET", "/api/rooms")
                response = conn.getresponse()
                response.read()
                ok = response.status < 500
            except Exception:
                conn.close()
                conn = self._connect()
            with self._lock:
                self.reads.append((began - self.t0, ok, (time.perf_counter() - began) * 1000))
            nxt += self.read_interval
            time.sleep(max(0.0, nxt - time.perf_counter()))

    def _writer(self) -> None:
        conn = self._connect()
        nxt = time.perf_counter()
        while not self.stop_event.is_set():
            try:
                body = json.dumps(writeprobe.slot(self.slot))
                self.slot += 1
                conn.request("POST", "/api/bookings", body, {"Content-Type": "application/json"})
                response = conn.getresponse()
                payload = response.read()
                if response.status == 201:
                    with self._lock:
                        self.acknowledged.append(json.loads(payload)["id"])
                else:
                    self.write_failures += 1
            except Exception:
                self.write_failures += 1
                conn.close()
                conn = self._connect()
            nxt += self.write_interval
            time.sleep(max(0.0, nxt - time.perf_counter()))

    def recent_failed_pct(self, seconds: float) -> float:
        with self._lock:
            recent = [ok for t, ok, _ in self.reads if t >= self.now() - seconds]
        return 100 * recent.count(False) / len(recent) if len(recent) >= 10 else 0.0

    def stop(self) -> None:
        self.stop_event.set()
        for t in self._threads:
            t.join(timeout=5)

    def summarize(self, o: Observed) -> None:
        o.reads = len(self.reads)
        o.failed = sum(1 for _, ok, _ in self.reads if not ok)
        o.slow = sum(1 for _, ok, ms in self.reads if ok and ms > SLOW_MS)
        o.outage_s = longest_gap([t for t, ok, _ in self.reads if ok], 0.0, self.now())
        o.writes_acknowledged = len(self.acknowledged)
        o.writes_failed = self.write_failures


def count_lost(base: str, ids: list[int], attempts: int = 5) -> int:
    """How many of the acknowledged bookings are gone. A booking that cannot be asked about counts as lost."""
    lost = 0
    for booking_id in ids:
        state = writeprobe.booking_state(base, booking_id, attempts)
        if state != "present":
            lost += 1
        if state == "unverified":
            attempts = 1  # the service had its chance to come back: do not wait as long for each of the others
    return lost
