"""What does tracing cost? The same closed loop load, with tracing off, at a ratio of 0.1, and at 1, interleaved."""

import http.client
import statistics
import threading
import time
import urllib.parse

from .cluster import Context, detect_context, sh, steady, wait_until
from .measure import percentile


def closed_loop(base: str, seconds: float, threads: int, warmup: float = 10) -> dict:
    stop = time.time() + warmup + seconds
    measure_from = time.time() + warmup
    latencies: list[float] = []
    lock = threading.Lock()

    def worker():
        parts = urllib.parse.urlsplit(base)
        conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=5)
        while time.time() < stop:
            began = time.time()
            try:
                conn.request("GET", "/api/rooms")
                conn.getresponse().read()
                ms = (time.time() - began) * 1000
                if began >= measure_from:
                    with lock:
                        latencies.append(ms)
            except Exception:
                conn.close()
                conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=5)

    pool = [threading.Thread(target=worker, daemon=True) for _ in range(threads)]
    for t in pool:
        t.start()
    for t in pool:
        t.join()
    return {"n": len(latencies), "rps": len(latencies) / seconds, "p50": percentile(latencies, 0.5), "p95": percentile(latencies, 0.95)}


def summarize_overhead(rounds: dict[str, list[dict]]) -> list[str]:
    """Median and spread of each setting, and whether the cost of tracing can be told from the noise of the runs."""
    lines = ["| Tracing | Runs | Throughput (req/s) | p50 (ms) | p95 (ms) |", "|---|---|---|---|---|"]
    stats = {}
    for name, runs in rounds.items():
        rps = [r["rps"] for r in runs]
        p50 = [r["p50"] for r in runs]
        p95 = [r["p95"] for r in runs]
        stats[name] = {"rps": rps, "p95": p95}
        lines.append(
            f"| {name} | {len(runs)} | {statistics.median(rps):.0f} ({min(rps):.0f} to {max(rps):.0f}) | "
            f"{statistics.median(p50):.1f} | {statistics.median(p95):.1f} ({min(p95):.1f} to {max(p95):.1f}) |"
        )
    off = stats.get("off")
    if off and len(off["p95"]) >= 2:
        noise = (max(off["p95"]) - min(off["p95"])) / statistics.median(off["p95"]) * 100
        lines.append("")
        lines.append(f"The repeated runs with tracing off differ by {noise:.0f} percent in p95: that is the noise of this measurement.")
        for name in rounds:
            if name == "off":
                continue
            delta = (statistics.median(stats[name]["p95"]) / statistics.median(off["p95"]) - 1) * 100
            verdict = "not distinguishable from the noise" if abs(delta) <= noise else ("a cost" if delta > 0 else "faster than off, which is noise or a warm-up effect")
            lines.append(f"- {name}: median p95 is {delta:+.0f} percent against off, {verdict}.")
    return lines


def cmd_overhead(args) -> int:
    ctx = detect_context(Context(namespace=args.namespace, release=args.release, base=args.base))
    settings = {"off": ["tracing.enabled=false"], "ratio 0.1": ["tracing.enabled=true", "tracing.sampleRatio=0.1"], "ratio 1": ["tracing.enabled=true", "tracing.sampleRatio=1.0"]}
    names = list(settings)
    results: dict[str, list[dict]] = {n: [] for n in names}
    for round_index in range(args.rounds):
        order = names[round_index % len(names):] + names[: round_index % len(names)]  # a different order every round
        for name in order:
            args_set = []
            for item in settings[name]:
                args_set += ["--set", item] if item.startswith("tracing.enabled") else ["--set-string", item]
            code, out = sh("helm", "upgrade", ctx.release, ctx.chart, "--namespace", ctx.namespace, "--reuse-values", *args_set, timeout=180)
            if code != 0:
                print("helm upgrade failed:", out)
                return 1
            wait_until(lambda: steady(ctx)[0], 240)
            print(f"round {round_index + 1}, tracing {name} ...", flush=True)
            result = closed_loop(ctx.base, args.seconds, args.concurrency)
            print(f"  {result['rps']:.0f} req/s, p50 {result['p50']:.1f} ms, p95 {result['p95']:.1f} ms")
            results[name].append(result)
    print("\n".join(summarize_overhead(results)))
    return 0
