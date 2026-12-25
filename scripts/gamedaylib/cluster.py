"""What the game day asks of the cluster: kubectl, helm, Prometheus, and the steady state."""

import json
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Context:
    namespace: str = "campusslot"
    release: str = "campusslot"
    base: str = "http://localhost:8080"
    prometheus: str = "http://localhost:9090"
    chart: str = str(Path(__file__).resolve().parents[2] / "helm" / "campusslot")
    has_rollout: bool = False
    has_operator: bool = False
    synchronous: bool = False
    nodes: int = 1
    old_database_uid: str = ""  # the pod that was deleted: a pod that is still terminating must not count as recovered

    @property
    def backend(self) -> str:
        return f"{self.release}-backend"

    @property
    def cluster(self) -> str:
        return f"{self.release}-pg"


def sh(*args: str, timeout: float = 60) -> tuple[int, str]:
    try:
        out = subprocess.run(list(args), capture_output=True, text=True, timeout=timeout)
        return out.returncode, out.stdout.strip()
    except subprocess.TimeoutExpired:
        return 124, ""


def must(*args: str, timeout: float = 60) -> str:
    """Run a command that the scenario depends on. When it fails, nothing was broken, and nothing was proven."""
    code, out = sh(*args, timeout=timeout)
    if code != 0:
        raise RuntimeError(f"exit code {code} from: {' '.join(args)}")
    return out


def kubectl_json(ctx: Context, *args: str) -> dict:
    code, out = sh("kubectl", *args, "-n", ctx.namespace, "-o", "json")
    return json.loads(out) if code == 0 and out else {}


def backend_pods(ctx: Context) -> list[dict]:
    items = kubectl_json(ctx, "get", "pods", "-l", "app.kubernetes.io/component=backend").get("items", [])
    return [p for p in items if not p["metadata"].get("deletionTimestamp")]


def backend_ready(ctx: Context) -> tuple[int, int]:
    """(ready backend pods, the number that the workload wants)."""
    kind = "rollout" if ctx.has_rollout else "deployment"
    wanted = kubectl_json(ctx, "get", kind, ctx.backend).get("spec", {}).get("replicas", 0)
    ready = sum(
        1
        for p in backend_pods(ctx)
        if all(c.get("ready") for c in p.get("status", {}).get("containerStatuses", [{}]))
        and p.get("status", {}).get("containerStatuses")
    )
    return ready, wanted


def backend_restarts(ctx: Context) -> int:
    return sum(
        c.get("restartCount", 0)
        for p in backend_pods(ctx)
        for c in p.get("status", {}).get("containerStatuses", [])
    )


def cluster_healthy(ctx: Context) -> bool:
    status = kubectl_json(ctx, "get", "cluster", ctx.cluster).get("status", {})
    return status.get("phase") == "Cluster in healthy state" and status.get("readyInstances") == status.get("instances")


def rollout_phase(ctx: Context) -> str:
    return kubectl_json(ctx, "get", "rollout", ctx.backend).get("status", {}).get("phase", "?")


def prometheus_alerts(ctx: Context) -> list[str] | None:
    query = 'ALERTS{alertstate="firing", alertname=~"CampusSlot.*"}'
    try:
        url = f"{ctx.prometheus}/api/v1/query?" + urllib.parse.urlencode({"query": query})
        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.load(response)
        return sorted({r["metric"]["alertname"] for r in data["data"]["result"]})
    except Exception:
        return None


def steady(ctx: Context) -> tuple[bool, str]:
    ready, wanted = backend_ready(ctx)
    if wanted == 0 or ready < wanted:
        return False, f"{ready} of {wanted} backend pods are ready"
    if ctx.has_operator and not cluster_healthy(ctx):
        return False, "the database cluster is not healthy"
    if ctx.has_rollout and rollout_phase(ctx) != "Healthy":
        return False, f"the rollout is {rollout_phase(ctx)}"
    for _ in range(5):
        try:
            with urllib.request.urlopen(ctx.base + "/api/rooms", timeout=3) as response:
                response.read()
        except Exception as exc:
            return False, f"a request failed: {type(exc).__name__}"
        time.sleep(0.2)
    return True, "healthy"


def wait_until(predicate, seconds: float, interval: float = 2.0) -> float | None:
    """Seconds until the predicate holds, or None when it did not within the time."""
    start = time.time()
    while time.time() - start < seconds:
        if predicate():
            return time.time() - start
        time.sleep(interval)
    return None


def helm_set(ctx: Context, *sets: str) -> None:
    args = ["helm", "upgrade", ctx.release, ctx.chart, "--namespace", ctx.namespace, "--reuse-values"]
    for s in sets:
        args += ["--set-string", s]
    code, out = sh(*args, timeout=180)
    if code != 0:
        raise RuntimeError(f"helm upgrade failed: {out}")


class Trickle:
    """A few requests per second while the system is being put back. A canary is judged by the traffic that it receives,
    and with none the analysis is inconclusive and the rollout waits for ever: after the load of a scenario has stopped,
    the release that undoes the fault would never finish. (The first run of the game day stopped there.)"""

    def __init__(self, base: str, per_second: float = 5):
        self.base = base
        self.interval = 1 / per_second
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        while not self.stop_event.is_set():
            try:
                with urllib.request.urlopen(self.base + "/api/rooms", timeout=3) as response:
                    response.read()
            except Exception:
                pass
            self.stop_event.wait(self.interval)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop_event.set()
        self.thread.join(timeout=5)


def detect_context(ctx: Context) -> Context:
    ctx.has_rollout = sh("kubectl", "get", "rollout", ctx.backend, "-n", ctx.namespace)[0] == 0
    ctx.has_operator = sh("kubectl", "get", "cluster", ctx.cluster, "-n", ctx.namespace)[0] == 0
    if ctx.has_operator:
        code, out = sh("kubectl", "get", "cluster", ctx.cluster, "-n", ctx.namespace, "-o", "jsonpath={.spec.postgresql.synchronous.method}")
        ctx.synchronous = bool(out)
    code, out = sh("kubectl", "get", "nodes", "--no-headers")
    ctx.nodes = len(out.splitlines()) if code == 0 else 1
    return ctx
