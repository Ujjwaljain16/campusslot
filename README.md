<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/campusslot-logo-dark.svg">
    <img alt="CampusSlot" src="docs/brand/campusslot-logo.svg" height="64">
  </picture>
</h1>

[![CI](https://github.com/Ujjwaljain16/campusslot/actions/workflows/ci-cd.yml/badge.svg?branch=main)](https://github.com/Ujjwaljain16/campusslot/actions/workflows/ci-cd.yml)

**A room-booking service that I use to build and operate a production-style delivery platform: signed releases, GitOps, canary rollouts that judge themselves, an operator-run database, policy at admission, and traces linked to metrics and logs. Every claim below was measured, and the transcript is in the repository.**

| 95 % | 0 of 961 | 709 of 709 | 6 of 6 | 148 s | 6 of 6 |
|:---:|:---:|:---:|:---:|:---:|:---:|
| fewer failed requests when a bad release ships as a canary | acknowledged writes lost while the database primary was killed | rows back after a point-in-time restore, in 53 s | network checks passed with default-deny policies (4 blocked, 2 allowed) | median from push to deployed | failure scenarios passed in the game day |

![CampusSlot day view](docs/evidence/app-desktop.png)

## What this is

CampusSlot lets people reserve a room for a time slot, and guarantees that two confirmed bookings can never overlap. The application is small on purpose (FastAPI, React, PostgreSQL, no login), so that the effort goes into how it is built, shipped, secured, observed and broken on purpose.

It covers the whole path of a change: tested and scanned on every push, built into signed images, checked again at admission, promoted through environments by Git, released as a canary that judges itself, run on a replicated database, watched through linked metrics, traces and logs, and broken on purpose to see what holds.

There are no real users. This is a portfolio and learning project, and it ran on a laptop, on throw-away [kind](https://kind.sigs.k8s.io/) clusters in GitHub Actions, and once on a short-lived EKS cluster that I destroyed.

## Demo

[![A broken release is rolled back by itself while a counter keeps sending requests](docs/demo/CampusSlot-demo.gif)](docs/demo/CampusSlot-demo.mp4)

A release that starts but never becomes ready, deployed live with `helm upgrade --atomic --timeout 60s` while a counter sends a request through the Ingress about every 120 ms. Helm rolled it back by itself at 63.3 s, and no user request failed (0 of 1600 in the drill's probe, 0 of 1179 in the page's counter). The animation is a 33 second highlight; [the full recording](docs/demo/CampusSlot-demo.mp4) is 4 minutes 22 seconds.

## End to end, measured

Each stage below has a write-up with the method and the transcript. For every drill I wrote a prediction before running it, and where the prediction was wrong, the document says so.

| Stage | What happens | Measured result | Details |
|---|---|---|---|
| 1. Correctness | Overlapping bookings are refused in three layers: validation, an application check, and a PostgreSQL `EXCLUDE` constraint on `tstzrange` | 60 backend tests, 7 on a real PostgreSQL including a concurrent race that creates exactly one booking, 12 frontend tests, coverage floor 85 % | [build log](docs/build-log.md#9-testing) |
| 2. Pipeline | Every push: lint, tests, dependency audits, secret scan, static analysis of Terraform and Helm, a Trivy gate, then images tagged with the commit SHA and a deploy to kind with a smoke test | Median 148 s from push to deployed. Documentation-only pushes skip the heavy jobs | [ci speed](docs/engineering/ci-speed.md) |
| 3. Supply chain | Each image gets signed build provenance and an SBOM. CI verifies them before deploying, and the cluster checks again at admission | Kyverno refused an image built before the attestations existed and accepted an attested one. A CEL policy refused off-registry, `latest` and untagged images | [supply chain](docs/engineering/supply-chain.md), [admission](docs/engineering/admission-and-network-policy.md) |
| 4. Infrastructure | Terraform builds a VPC and an EKS cluster | 48 resources applied for real and destroyed again, for about 6 US cents | [build log](docs/build-log.md#12-terraform) |
| 5. Environments | dev, staging and prod are directories in Git, applied by an Argo CD ApplicationSet. Promotion is a pull request, checked by rules in CI | A build reached dev in 62 s and staging 35 s after its own promotion. A promotion that skipped dev was refused. A manual scale and a deleted Service were undone in 2 s | [environments and promotion](docs/engineering/environments-and-promotion.md) |
| 6. Release | A new version starts as a canary with 10 % of the traffic, judged by its own error ratio and latency. A release that never becomes ready is rolled back by Helm | The same bad release failed **535 of 1,800 requests on a plain Deployment and 27 as a canary (95 % fewer)**, aborted in 79 s at 10 %. A release that never became ready rolled back by itself with **0 of 4800 requests failed**. Rolling updates lose no requests after an 8 s `preStop` delay (6 of 6, against 8 of 8 that lost 1 or 2 before) | [canary releases](docs/engineering/canary-releases.md), [bad release](docs/engineering/bad-release-drill.md), [resilience](docs/engineering/resilience.md) |
| 7. Network | Default-deny network policies with an allow list per component | 2 of 6 connection checks passed before, **6 of 6 after**, and bookings and metrics kept working | [network policy](docs/engineering/admission-and-network-policy.md) |
| 8. Data | PostgreSQL run by CloudNativePG with a replica and a WAL archive in an object store, and a range index for the overlap query | A primary killed under load: a replica took over in about 20 s and **0 of 961 acknowledged writes were lost** (four runs). A restore to a chosen point in time returned **709 of 709 rows in 53 s**. The overlap query reads 30 pages from 1 thousand to 200 thousand rows, against 2469 before the index | [database reliability](docs/engineering/database-reliability.md), [data scale](docs/engineering/data-scale.md) |
| 9. Observability | Prometheus metrics, Loki logs and Tempo traces, linked by trace id. Two SLOs with burn-rate alerts and a runbook per alert | One slow request followed from the metric to its trace to its log line: **412 of 415 ms outside the database**. In a drill the alert fired after 185 s and resolved 52 s after the fix. Tracing costs **+53 to +61 % p95 at full sampling** under saturation (I predicted a few percent), so it is off by default | [linked signals](docs/engineering/linked-signals.md), [slo](docs/engineering/slo.md) |
| 10. Failure | A game day: six failure scenarios under steady load, each against a hypothesis written before | Backend pod killed, database pod deleted, primary killed, bad and slow release, node drained: all passed, with no acknowledged write lost | [game day](docs/engineering/game-day.md) |

The drills ran on GitHub-hosted runners, so the numbers come from a shared 4 vCPU machine with a kind cluster. They show behaviour (what is refused, what is undone, how long a takeover takes), not the capacity of a production cluster. The full walkthrough of how it was built, with the failures along the way, is the [build log](docs/build-log.md).

## See it run

Screenshots are from the real runs. The terminal images are rendered from the recorded transcripts in [`docs/evidence/v2`](docs/evidence/v2), line for line, because those drills ran on throw-away clusters in CI.

**A bad release, with and without a canary.** The same release fails 30 % of its requests. On a plain Deployment every pod gets it and 535 of 1,800 requests fail. As a canary it gets 10 % of the traffic, its own error ratio breaches the limit three times, and Argo Rollouts aborts it at 78.7 s: 27 failed.

![A plain Deployment against a canary rollout of the same bad release](docs/evidence/v2/img/canary-vs-deployment.png)

**The database primary is killed while users write.** CloudNativePG promotes the replica and every acknowledged booking is still there afterwards. Then every booking is deleted by mistake, and a second cluster is restored from the WAL archive to the moment before.

![The primary killed under writes: a replica takes over and no acknowledged write is lost](docs/evidence/v2/img/database-failover.png)

![Point-in-time recovery: 709 rows at the time T, 709 rows in the restored cluster](docs/evidence/v2/img/point-in-time-recovery.png)

**Default-deny networking.** The same six connection checks before and after the policies. The four that must be blocked are blocked, and the two that the application needs stay open.

![Six connection checks before and after the network policies](docs/evidence/v2/img/network-policy.png)

**One slow request, from the metric to the trace to the log line.** The breach shows up in the SLO metric, Tempo finds the request by its duration, the trace says 412 of its 415 ms were outside the database, and Loki returns its log line by trace id alone.

![A slow request followed through the metric, the trace and the log line](docs/evidence/v2/img/trace-chain.png)

<table>
  <tr>
    <td width="50%"><img src="docs/evidence/github-actions-run.png" alt="A green pipeline run with every job"><br><sub>The pipeline: tests, scans, signed images and a deploy to kind on every push</sub></td>
    <td width="50%"><img src="docs/evidence/argocd-application.png" alt="Argo CD showing the application synced and healthy"><br><sub>Argo CD keeps the cluster equal to Git and undoes manual changes to what Git declares</sub></td>
  </tr>
  <tr>
    <td><img src="docs/evidence/grafana-dashboard-with-logs.png" alt="Grafana dashboard with metrics and logs"><br><sub>Grafana: request rate, latency percentiles, rejected bookings by layer, and the logs</sub></td>
    <td><img src="docs/evidence/alert-firing.png" alt="An alert firing in Prometheus during a drill"><br><sub>An alert firing in Prometheus during a drill, with a runbook behind it</sub></td>
  </tr>
  <tr>
    <td><img src="docs/evidence/terminal-terraform-apply2-transcript.png" alt="terraform apply creating the EKS node group"><br><sub>Terraform on AWS: a VPC and an EKS cluster, applied and destroyed for about 6 US cents</sub></td>
    <td><img src="docs/evidence/app-mobile.png" alt="The booking page on a phone-sized screen" width="260"><br><sub>The application itself, on a phone-sized screen</sub></td>
  </tr>
</table>

## Architecture

```
  Browser
     |
  Ingress (nginx) ---- weight 10 -> 50 -> 100 ----+
     |                                            |
  frontend (nginx, non-root)             canary Service (new pods)
     |  /api                              stable Service (old pods)
     v                                            |
  backend (FastAPI, Argo Rollout) <---------------+   metrics of the canary pods only
     |   |                                              judged by an AnalysisTemplate (Prometheus)
     |   +--- traces (OTLP) ---> Tempo ---+
     |   +--- JSON logs ---> Alloy ---> Loki ---+----> Grafana  (metric -> trace -> log by trace id)
     |   +--- /metrics ---> Prometheus -----------+
     v
  PostgreSQL (CloudNativePG: primary + replica, failover, WAL archive to an object store)

  git push -> GitHub Actions -> tests, scans, signed images -> GHCR (tag = commit SHA)
  gitops/envs/{dev,staging,prod} -> Argo CD ApplicationSet -> one namespace per environment
  admission: Kubernetes CEL policy + Kyverno attestation check + default-deny NetworkPolicies
  Terraform -> VPC + EKS (shown once, then destroyed)
```

Four decisions shape it:

- **Liveness and readiness are different questions.** `/health` never touches the database, so a database outage cannot restart pods. `/ready` does, so a pod without a database gets no traffic.
- **A release is judged by what users experience.** A canary receives a share of the traffic, and its own error ratio and latency decide whether it continues or is aborted.
- **Promotion is a commit with rules.** Staging takes only what dev runs, prod only what staging runs, and the rules are tested and enforced on every pull request.
- **Nothing secret is in Git.** Passwords live in Secrets created at install time, and images are only run if CI built and attested them.

## How I test it

Each drill is a script plus a document with the prediction written first. The drills run as jobs of [`.github/workflows/drills.yml`](.github/workflows/drills.yml) on a kind cluster that exists for the length of the job, so none of it needs a laptop cluster:

```bash
git push -f origin main:refs/heads/drill/phase1   # canary; phase2 policies, phase3 database,
                                                  # phase4 linked signals, phase5 environments, phase6 game day
gh run download <run-id>                          # the transcripts come back as artifacts
```

The transcripts are in [`docs/evidence/v2`](docs/evidence/v2). Several first runs were wrong, and the documents keep that: a green job once hid a drill that never ran, a canary aborted a bad release at 50 percent of the traffic because its first pause was shorter than its own analysis (lengthened, and the drill repeated), a test pod was refused for the wrong reason, and a game day harness reported a recovery of 0.1 s because it looked at a pod that was still terminating. [Running the drills](docs/v2/RUNNING-THE-DRILLS.md) describes the method.

## Run it

Without Docker, against SQLite:

```bash
cd backend && pip install -r requirements-dev.txt
DATABASE_URL=sqlite:///./local.db alembic upgrade head
DATABASE_URL=sqlite:///./local.db uvicorn app.main:app --port 8000
cd ../frontend && npm ci && npm run dev          # http://localhost:5173
```

With Docker Compose (PostgreSQL included):

```bash
cp .env.example .env        # put a random password in .env, which is git-ignored
docker compose up --build -d                     # http://localhost:3000
```

On Kubernetes, with the images that CI built for a commit:

```bash
minikube start -p campusslot --memory=3500 --cpus=3 --addons=ingress,metrics-server
scripts/install-monitoring.sh && scripts/deploy-local.sh <commit-sha>
ROLLOUT=1 scripts/deploy-local.sh <commit-sha>   # as a canary rollout (after scripts/install-rollouts.sh)
```

The tests:

```bash
cd backend && pytest --cov=app --cov-fail-under=85          # 60 tests on SQLite
POSTGRES_TEST_URL=postgresql+psycopg://... pytest -m postgres   # 7 tests on a real PostgreSQL
cd frontend && npm test
python -m unittest discover -s scripts/tests                # 46 tests of the promotion rules and the game day
```

## Repository map

```
backend/        FastAPI app, Alembic migrations, tests, tracing, fault switch for drills
frontend/       React 19 and Vite app, nginx config
helm/           The chart: Deployment or Argo Rollout, CloudNativePG cluster, network policies, alert rules
gitops/         One values file per environment, the ApplicationSet, Argo CD values
policies/       Admission policy (CEL) and the Kyverno attestation policy
monitoring/     Prometheus, Loki, Alloy and Tempo values, Grafana dashboards
terraform/      VPC and EKS
scripts/        Installers, drill scripts, the promotion tool, the game day orchestrator, tests
ci/, k8s/       kind cluster configurations, namespaces
docs/           engineering/ (measured decisions), adr/ (20 decision records), runbooks/, evidence/, v2/ (the drill plan), course/, build-log.md
.github/        The pipeline, the drills, the promotion workflow
```

## Decisions and write-ups

- [20 decision records](docs/adr/README.md): the options, the choice, the consequences, and what I would do in production.
- [`docs/engineering`](docs/engineering): one measured write-up per topic (canary, database, policies, tracing, promotion, game day, performance, sizing, supply chain, resilience, SLOs, and more).
- [Runbooks](docs/runbooks/README.md) for every alert.
- [Drill status](docs/v2/README.md): each phase, what it claims, and what was measured.

## Known limits

Stated plainly, because they are part of the result:

- **All drills ran on kind clusters on shared GitHub runners.** A node is a container, the volumes are local, and a drain is gentle compared with a lost machine. The results show that the defences work there, not how long a real node loss takes.
- **Production was declared, rendered and tested in CI, and never deployed.** The `Promote` workflow, which opens the promotion pull request, has not been run yet.
- **Synchronous and asynchronous replication could not be told apart.** Both lost no writes under the load of the drills. That synchronous replication prevents the loss is the design of the setting, not something these runs proved.
- **Argo CD undoes what Git declares and not what Git does not mention.** A value that was changed by hand was put back in 2 s, and an environment variable added by hand stayed while the application reported `Synced`. A remedy (server-side diff, or an admission rule) is not built.
- **Tracing is expensive under saturation** and the instrumentation is not optimised. It stays off by default.
- **The Kyverno policy uses `ClusterPolicy`,** which Kyverno marks deprecated in favour of `ImageValidatingPolicy`. It works on the version that ran.
- **The Tempo chart (single binary) is deprecated** and works. A production setup would use the distributed chart.
- **The application has no authentication.** I left it out on purpose, because it would add code without adding to the delivery story.
- **Alerts reach nobody:** there is no Alertmanager, so an alert is visible in Prometheus only.
- **EKS ran for under an hour and carried no workload.**

## History

CampusSlot started as my final project for a DevOps and cloud course: the application, the pipeline, Terraform, Helm, monitoring and GitOps. That version is tagged `v1.0-capstone`, its walkthrough is the [build log](docs/build-log.md), and the course presentation and grading checklist are in [`docs/course`](docs/course). I built the reliability layer afterwards on a separate branch and merged it into `main` once all six drills had run.
