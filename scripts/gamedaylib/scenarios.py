"""The scenarios. Each one: what is broken, how to tell that the system is back, and the hypothesis."""

from dataclasses import dataclass

from .cluster import (
    Context,
    backend_pods,
    backend_ready,
    cluster_healthy,
    helm_set,
    kubectl_json,
    must,
    rollout_phase,
    wait_until,
)
from .measure import Hypothesis


@dataclass
class Scenario:
    name: str
    title: str
    hypothesis: Hypothesis
    why: str  # what is expected, and the reason, in a sentence
    applicable: callable  # (Context) -> (bool, reason)
    inject: callable  # (Context) -> None
    recovered: callable  # (Context) -> bool
    reset: callable = lambda ctx: None
    recovery_limit_s: float = 120
    inject_at_s: float = 15
    tail_s: float = 15
    abortable: bool = True  # stop early when more than half of the reads fail for 20 seconds


def _ok(_):
    return True, ""


def kill_backend_pod(ctx: Context) -> None:
    pods = backend_pods(ctx)
    if not pods:
        raise RuntimeError("there is no backend pod to delete")
    must("kubectl", "delete", "pod", pods[0]["metadata"]["name"], "-n", ctx.namespace, "--wait=false")


def kill_database_pod(ctx: Context) -> None:
    pod = f"{ctx.release}-postgres-0"
    ctx.old_database_uid = must("kubectl", "get", "pod", pod, "-n", ctx.namespace, "-o", "jsonpath={.metadata.uid}")
    must("kubectl", "delete", "pod", pod, "-n", ctx.namespace, "--wait=false")


def database_pod_back(ctx: Context) -> bool:
    items = kubectl_json(ctx, "get", "pods", "-l", "app.kubernetes.io/component=postgres").get("items", [])
    # The deleted pod stays in the list, and Ready, until it has stopped. Only a different pod counts as the database
    # being back. (The first run of the game day measured a recovery of 0.1 s because it looked at the old pod.)
    items = [p for p in items if p["metadata"].get("uid") != ctx.old_database_uid and not p["metadata"].get("deletionTimestamp")]
    return bool(items) and all(
        c.get("ready") for p in items for c in p.get("status", {}).get("containerStatuses", [{"ready": False}])
    )


def kill_primary(ctx: Context) -> None:
    primary = must("kubectl", "get", "cluster", ctx.cluster, "-n", ctx.namespace, "-o", "jsonpath={.status.currentPrimary}")
    if not primary:
        raise RuntimeError("the cluster has no primary")
    must("kubectl", "delete", "pod", primary, "-n", ctx.namespace, "--grace-period=0", "--force", "--wait=false")


def release_with(ctx: Context, setting: str) -> None:
    helm_set(ctx, setting)


def reset_release(ctx: Context) -> None:
    helm_set(ctx, "backend.env.FAULT_ERROR_RATE=0", "backend.env.FAULT_LATENCY_MS=0")
    wait_until(lambda: rollout_phase(ctx) == "Healthy", 240)


def database_nodes(ctx: Context) -> set[str]:
    """The nodes that hold a database pod. Its volume is local to the node, so draining that node is the loss of the
    database and not a test of the backend, and it is a different scenario."""
    items = kubectl_json(ctx, "get", "pods", "-l", "app.kubernetes.io/component=postgres").get("items", [])
    items += kubectl_json(ctx, "get", "pods", "-l", "cnpg.io/cluster").get("items", [])
    return {p["spec"].get("nodeName", "") for p in items}


def drain_busiest_node(ctx: Context) -> None:
    per_node: dict[str, int] = {}
    avoid = database_nodes(ctx)
    for pod in backend_pods(ctx):
        node = pod["spec"].get("nodeName", "")
        if node not in avoid:
            per_node[node] = per_node.get(node, 0) + 1
    if not per_node:
        raise RuntimeError("every node with a backend pod also holds the database: nothing to drain without removing the database")
    node = max(per_node, key=per_node.get)
    ctx.__dict__["drained"] = node
    must("kubectl", "drain", node, "--ignore-daemonsets", "--delete-emptydir-data", "--timeout=120s", timeout=150)


def uncordon(ctx: Context) -> None:
    node = ctx.__dict__.pop("drained", None)
    if node:
        must("kubectl", "uncordon", node)


def aborted(ctx: Context) -> bool:
    return rollout_phase(ctx) == "Degraded"


SCENARIOS: list[Scenario] = [
    Scenario(
        name="backend-pod-kill",
        title="One backend pod is deleted",
        hypothesis=Hypothesis(max_failed_pct=0.5, max_outage_s=3, max_lost_writes=0, max_recovery_s=90, max_backend_restarts=0),
        why="The pod stays in the service for 8 seconds while it stops (preStop), the other pod serves, and a new one starts. "
        "Measured before in docs/engineering/resilience.md: 0 failed of 600.",
        applicable=_ok,
        inject=kill_backend_pod,
        recovered=lambda ctx: backend_ready(ctx)[0] == backend_ready(ctx)[1] and backend_ready(ctx)[1] > 0,
    ),
    Scenario(
        name="database-pod-restart",
        title="The only database pod is deleted",
        hypothesis=Hypothesis(max_outage_s=90, max_lost_writes=0, max_recovery_s=120, max_backend_restarts=0),
        why="Reads and writes fail while the database is away, as handled 503 answers (a liveness probe that does not depend on "
        "the database keeps the backend from restarting). The data is on the volume, so no acknowledged write is lost.",
        applicable=lambda ctx: (not ctx.has_operator, "the database is run by the operator: use database-primary-failover"),
        inject=kill_database_pod,
        recovered=database_pod_back,
        abortable=False,
    ),
    Scenario(
        name="database-primary-failover",
        title="The primary database pod is killed with no grace period",
        hypothesis=Hypothesis(max_outage_s=30, max_lost_writes=0, max_recovery_s=180, max_backend_restarts=0),
        why="The operator promotes the replica and the -rw Service follows. With asynchronous replication, the last few "
        "writes can be lost, and a loss is a finding. Synchronous replication must lose none.",
        applicable=lambda ctx: (ctx.has_operator, "the database is not run by the operator (postgres.operator.enabled)"),
        inject=kill_primary,
        recovered=cluster_healthy,
        abortable=False,
        recovery_limit_s=240,
    ),
    Scenario(
        name="bad-release",
        title="A release that is ready but fails 30 percent of its requests",
        hypothesis=Hypothesis(max_failed_pct=5, max_lost_writes=0, max_recovery_s=150),
        why="The canary receives 10 percent of the traffic, its own error ratio breaches 2 percent, and the rollout aborts. "
        "About 3 percent of the requests fail until then (docs/engineering/canary-releases.md).",
        applicable=lambda ctx: (ctx.has_rollout, "the backend is a Deployment (rollout.enabled)"),
        inject=lambda ctx: release_with(ctx, "backend.env.FAULT_ERROR_RATE=0.3"),
        recovered=aborted,
        reset=reset_release,
        recovery_limit_s=240,
    ),
    Scenario(
        name="slow-release",
        title="A release that is ready but takes 400 ms for every request",
        hypothesis=Hypothesis(max_failed_pct=1, max_slow_pct=15, max_lost_writes=0, max_recovery_s=150),
        why="The canary's share of fast requests falls under 95 percent and the rollout aborts. Only the canary's share of "
        "the traffic (10 percent, then 50 percent if it got that far) is slow.",
        applicable=lambda ctx: (ctx.has_rollout, "the backend is a Deployment (rollout.enabled)"),
        inject=lambda ctx: release_with(ctx, "backend.env.FAULT_LATENCY_MS=400"),
        recovered=aborted,
        reset=reset_release,
        recovery_limit_s=240,
    ),
    Scenario(
        name="node-drain",
        title="The node with most backend pods is drained",
        hypothesis=Hypothesis(max_failed_pct=1, max_outage_s=5, max_lost_writes=0, max_recovery_s=180),
        why="The disruption budget keeps one backend pod, the others move to another node, and the traffic follows the ready pods.",
        applicable=lambda ctx: (ctx.nodes >= 2, "the cluster has one node: a drain would remove everything"),
        inject=drain_busiest_node,
        recovered=lambda ctx: backend_ready(ctx)[0] == backend_ready(ctx)[1] and backend_ready(ctx)[1] > 0,
        reset=uncordon,
        recovery_limit_s=240,
    ),
]
