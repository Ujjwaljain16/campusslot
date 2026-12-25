#!/usr/bin/env python3
"""A game day: break the system on purpose, one failure after another, under steady traffic, and judge each
failure against a hypothesis that was written down before it was run.

    python scripts/gameday.py list
    python scripts/gameday.py run --scenarios backend-pod-kill,bad-release --out gameday.md
    python scripts/gameday.py run --scenarios all --out gameday.md
    python scripts/gameday.py overhead --rounds 3 --seconds 45

For every scenario the tool does the same, so that the scenarios can be compared:

  1. it checks the steady state (every backend pod ready, requests answered) and refuses to break a system
     that is not healthy, because then the result would not say what the failure did
  2. it starts the load: reads and writes through the ingress, at a fixed rate, and a watcher of the alerts
  3. it injects the failure, and watches until the system has recovered (or the time for it has run out)
  4. it stops the load, and checks that every write that was acknowledged still exists
  5. it compares what it saw with the hypothesis of the scenario, and says PASS or FAIL for every number
  6. it puts the system back, and waits for the steady state again before the next scenario

The hypotheses are in gamedaylib/scenarios.py, next to the failures, and the numbers in them are the ones of the method documents
of the earlier phases (docs/engineering). A FAIL is a finding, and it is reported with the numbers, not hidden.

Needs the ingress on http://localhost:8080 and, for the alerts, Prometheus on http://localhost:9090. Standard library
only. Method and results: docs/engineering/game-day.md
"""

import argparse
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gamedaylib.cluster import (  # noqa: E402
    Context,
    Trickle,
    backend_restarts,
    detect_context,
    prometheus_alerts,
    steady,
    wait_until,
)
from gamedaylib.measure import Hypothesis, Load, Observed, count_lost, evaluate  # noqa: E402
from gamedaylib.overhead import cmd_overhead  # noqa: E402
from gamedaylib.scenarios import SCENARIOS, Scenario  # noqa: E402


def run_scenario(ctx: Context, s: Scenario, first_slot: int) -> tuple[Observed, list[tuple[str, bool, str]]]:
    o = Observed()
    hypothesis = s.hypothesis
    if s.name == "database-primary-failover" and not ctx.synchronous:
        # With asynchronous replication a few acknowledged writes may be lost. Five is the largest loss that this
        # drill accepts as "the window is small", and the number is reported either way.
        hypothesis = Hypothesis(**{**s.hypothesis.__dict__, "max_lost_writes": 5})

    restarts_before = backend_restarts(ctx)
    load = Load(ctx.base, first_slot=first_slot)
    stop_alerts = threading.Event()
    alerts_seen: dict[str, float] = {}

    def watch_alerts():
        while not stop_alerts.is_set():
            names = prometheus_alerts(ctx)
            for name in names or []:
                alerts_seen.setdefault(name, load.now())
            stop_alerts.wait(5)

    watcher = threading.Thread(target=watch_alerts, daemon=True)
    load.start()
    watcher.start()
    try:
        time.sleep(s.inject_at_s)
        injected_at = load.now()
        print(f"  +{injected_at:5.0f} s  inject: {s.title}", flush=True)
        try:
            s.inject(ctx)
        except Exception as exc:
            o.aborted = f"the injection failed: {exc}"
        if not o.aborted:
            began = time.time()
            while time.time() - began < s.recovery_limit_s:
                if s.recovered(ctx):
                    o.recovery_s = load.now() - injected_at  # with the time that the injection itself took
                    print(f"  +{load.now():5.0f} s  recovered after {o.recovery_s:.0f} s", flush=True)
                    break
                if s.abortable and load.recent_failed_pct(20) > 50:
                    o.aborted = "more than half of the reads failed for 20 seconds: stopped to protect the system"
                    break
                time.sleep(2)
            else:
                print(f"  +{load.now():5.0f} s  not recovered within {s.recovery_limit_s:.0f} s", flush=True)
        time.sleep(s.tail_s)
    finally:
        load.stop()
        stop_alerts.set()

    load.summarize(o)
    o.backend_restarts = backend_restarts(ctx) - restarts_before
    o.alerts = sorted(alerts_seen)
    if alerts_seen:
        o.first_alert_s = min(alerts_seen.values()) - injected_at
    print("  verifying the acknowledged writes ...", flush=True)
    o.lost_writes = count_lost(ctx.base, load.acknowledged)
    return o, evaluate(hypothesis, o)


def render_report(rows: list[dict], ctx: Context) -> str:
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"# Game day, {stamp}",
        "",
        f"Namespace `{ctx.namespace}`, {ctx.nodes} node(s). Rollout: {ctx.has_rollout}. Database operator: {ctx.has_operator}"
        + (f" (synchronous: {ctx.synchronous})." if ctx.has_operator else "."),
        "Load per scenario: 10 reads and 3 writes per second through the ingress.",
        "",
        "| Scenario | Verdict | Failed reads | Longest gap | Writes lost | Recovery | Alert seen |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        o: Observed = r["observed"]
        if r["skipped"]:
            lines.append(f"| `{r['name']}` | skipped | | | | | {r['skipped']} |")
            continue
        verdict = "PASS" if all(ok for _, ok, _ in r["checks"]) else "**FAIL**"
        alert = f"{o.alerts[0]} after {o.first_alert_s:.0f} s" if o.alerts and o.first_alert_s is not None else "none"
        lines.append(
            f"| `{r['name']}` | {verdict} | {o.failed} of {o.reads} ({o.failed_pct:.2f} %) | {o.outage_s:.1f} s | "
            f"{o.lost_writes} of {o.writes_acknowledged} | "
            f"{'not recovered' if o.recovery_s is None else f'{o.recovery_s:.0f} s'} | {alert} |"
        )
    for r in rows:
        if r["skipped"]:
            continue
        s: Scenario = r["scenario"]
        lines += ["", f"## {s.title}", "", f"**Hypothesis.** {s.why}", ""]
        for what, held, detail in r["checks"]:
            lines.append(f"- {'PASS' if held else '**FAIL**'} {what}: {detail}")
        if r["observed"].note:
            lines.append(f"- note: {r['observed'].note}")
    return "\n".join(lines) + "\n"


def verdict(wanted: list[Scenario], rows: list[dict], stopped_after: str) -> list[str]:
    """Why the game day did not succeed, or nothing. A scenario that does not apply to this installation is no problem,
    as long as at least one other did run."""
    problems = [r["name"] for r in rows if not r["skipped"] and not all(ok for _, ok, _ in r["checks"])]
    problems += [f"{r['name']} ({r['skipped']})" for r in rows if r["skipped"].startswith("not steady")]
    if stopped_after:
        not_run = [s.name for s in wanted[len(rows):]]
        problems.append(f"no steady state after {stopped_after}" + (f", not run: {', '.join(not_run)}" if not_run else ""))
    if all(r["skipped"] for r in rows):
        problems.append("no scenario was run")
    return problems


def cmd_list(_args) -> int:
    for s in SCENARIOS:
        print(f"{s.name:<28} {s.title}")
    return 0


def cmd_run(args) -> int:
    ctx = detect_context(Context(namespace=args.namespace, release=args.release, base=args.base, prometheus=args.prometheus))
    wanted = [s for s in SCENARIOS if args.scenarios == "all" or s.name in args.scenarios.split(",")]
    if not wanted:
        print("no scenario matches. Known:", ", ".join(s.name for s in SCENARIOS))
        return 2
    rows = []
    stopped_after = ""
    slot = args.first_slot
    for s in wanted:
        print(f"== {s.name}: {s.title}", flush=True)
        ok, reason = s.applicable(ctx)
        if not ok:
            print(f"  skipped: {reason}")
            rows.append({"name": s.name, "scenario": s, "skipped": reason, "observed": Observed(), "checks": []})
            continue
        healthy, detail = steady(ctx)
        if not healthy:
            print(f"  skipped: the steady state does not hold ({detail}). A failure on a system that is not healthy proves nothing.")
            rows.append({"name": s.name, "scenario": s, "skipped": f"not steady: {detail}", "observed": Observed(), "checks": []})
            continue
        try:
            observed, checks = run_scenario(ctx, s, slot)
        finally:
            reset_error = ""
            with Trickle(ctx.base):
                try:
                    s.reset(ctx)
                except Exception as exc:
                    reset_error = str(exc)
        slot += 5_000
        if reset_error:
            checks.append(("the system was put back", False, reset_error))
        for what, held, detail in checks:
            print(f"  {'PASS' if held else 'FAIL'}  {what}: {detail}")
        rows.append({"name": s.name, "scenario": s, "skipped": "", "observed": observed, "checks": checks})
        print("  waiting for the steady state ...", flush=True)
        with Trickle(ctx.base):
            returned = wait_until(lambda: steady(ctx)[0], 300)
        if returned is None:
            print("  the system did not return to the steady state: stopping the game day here")
            stopped_after = s.name
            break
    report = render_report(rows, ctx)
    Path(args.out).write_text(report, encoding="utf-8", newline="\n")
    print(f"\nwrote {args.out}")
    problems = verdict(wanted, rows, stopped_after)
    print("FAILED: " + "; ".join(problems) if problems else "every scenario held")
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("list").set_defaults(func=cmd_list)
    for name, func in (("run", cmd_run), ("overhead", cmd_overhead)):
        p = sub.add_parser(name)
        p.add_argument("--namespace", default="campusslot")
        p.add_argument("--release", default="campusslot")
        p.add_argument("--base", default="http://localhost:8080")
        p.set_defaults(func=func)
        if name == "run":
            p.add_argument("--prometheus", default="http://localhost:9090")
            p.add_argument("--scenarios", default="all", help="a comma separated list, or all")
            p.add_argument("--out", default="gameday.md")
            p.add_argument("--first-slot", type=int, default=10_000, help="the first booking slot of the writes; a second game day on the same data needs another one")
        else:
            p.add_argument("--rounds", type=int, default=3)
            p.add_argument("--seconds", type=float, default=45)
            p.add_argument("--concurrency", type=int, default=8)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
