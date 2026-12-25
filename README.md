<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/campusslot-logo-dark.svg">
  <img alt="CampusSlot" src="docs/brand/campusslot-logo.svg" height="80">
</picture>

### Kubernetes delivery, progressive releases, and reliability engineering

A room-booking application backed by a production-style delivery platform
with GitOps, automated canary analysis, database failover, and controlled
failure experiments.

[![CI](https://github.com/Ujjwaljain16/campusslot/actions/workflows/ci-cd.yml/badge.svg?branch=main)](https://github.com/Ujjwaljain16/campusslot/actions/workflows/ci-cd.yml)
[![Kubernetes](https://img.shields.io/badge/Kubernetes-326CE5?logo=kubernetes&logoColor=white)](https://kubernetes.io/)
[![Terraform](https://img.shields.io/badge/Terraform-844FBA?logo=terraform&logoColor=white)](https://www.terraform.io/)
[![Argo CD](https://img.shields.io/badge/Argo_CD-EF7B4D?logo=argo&logoColor=white)](https://argo-cd.readthedocs.io/)
[![Helm](https://img.shields.io/badge/Helm-0F1689?logo=helm&logoColor=white)](https://helm.sh/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)

[Demo](#demo) · [Quickstart](#quickstart) · [Architecture](#architecture) · [Reliability](#reliability-experiments) · [Game Day](#game-day) · [Documentation](#documentation)

</div>

---

## Overview

CampusSlot is a room reservation application built to explore how
software is delivered, secured, observed, and recovered on Kubernetes.

The application provides a real workload with a strict consistency
requirement. Two confirmed reservations for the same room must never
overlap.

The platform handles everything from a Git commit to deployment,
including automated testing, signed container artifacts, GitOps
promotion, progressive delivery, database replication, and monitoring.

Its reliability mechanisms are evaluated through controlled failure
experiments with recorded predictions, measurements, and transcripts.

## Engineering highlights

| Experiment | Measured result |
|---|---|
| Canary deployment | **95% fewer failed requests** during a faulty release |
| PostgreSQL failover | **0 of 961 acknowledged writes lost** across four runs |
| Point-in-time recovery | **709/709 rows restored in 53 seconds** |
| CI/CD delivery time | **214 seconds** median from push to deployment |
| Network isolation | **6/6 connectivity checks passed** |
| Failure testing | **6/6 game day scenarios passed** |
| Infrastructure provisioning | **48 AWS resources** provisioned and destroyed through Terraform |

The reliability experiments ran on ephemeral Kubernetes clusters using
kind and GitHub-hosted runners. AWS infrastructure provisioning was
validated separately on a short-lived EKS environment.

[Engineering reports](docs/engineering/) ·
[Experiment transcripts](docs/evidence/v2/) ·
[Architecture decisions](docs/adr/README.md)

## Demo

### Automatic rollback under continuous traffic

[![CampusSlot automatically rolling back a failed deployment](docs/demo/CampusSlot-demo.gif)](docs/demo/CampusSlot-demo.mp4)

A faulty release starts successfully but never becomes ready.
Continuous requests are sent through the Kubernetes Ingress while
Helm attempts the upgrade.

| Measurement | Result |
|---|---:|
| Configured deployment timeout | 60 s |
| Automatic rollback | 63.3 s |
| Failed requests — drill probe | 0 / 1,600 |
| Failed requests — application counter | 0 / 1,179 |
| Manual intervention | None |

[Watch the full recording](docs/demo/CampusSlot-demo.mp4) ·
[Read the rollback experiment](docs/engineering/bad-release-drill.md)

<details>
<summary><strong>View the room-booking application</strong></summary>

![CampusSlot room booking dashboard](docs/evidence/app-desktop.png)

The application supports room reservations, time-slot availability,
and conflict prevention.

<img src="docs/evidence/app-mobile.png" alt="CampusSlot mobile interface" width="280">

</details>

## Quickstart

### Run locally with Docker Compose

Prerequisites:

- Git
- Docker with Docker Compose

```bash
git clone https://github.com/Ujjwaljain16/campusslot.git
cd campusslot

cp .env.example .env
```

Replace the example PostgreSQL password in `.env` with a random
local password and update the corresponding database URL if used.

```bash
docker compose up --build -d
```

Open [http://localhost:3000](http://localhost:3000).

Docker Compose starts the application and PostgreSQL locally.

To stop the environment:

```bash
docker compose down
```

<details>
<summary><strong>Run without Docker using SQLite</strong></summary>

Create and activate a Python virtual environment, then run the
following commands from the repository root.

**Terminal 1 — Backend**

```bash
cd backend

pip install -r requirements-dev.txt

DATABASE_URL=sqlite:///./local.db alembic upgrade head

DATABASE_URL=sqlite:///./local.db \
  uvicorn app.main:app --port 8000
```

**Terminal 2 — Frontend**

```bash
cd frontend
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173).

PostgreSQL is required to exercise the database-level exclusion
constraint and PostgreSQL-specific integration tests.

</details>

<details>
<summary><strong>Deploy locally on Kubernetes</strong></summary>

With Minikube, Helm, kubectl, and the required container images available:

```bash
minikube start \
  -p campusslot \
  --memory=3500 \
  --cpus=3 \
  --addons=ingress,metrics-server
```

Install monitoring and deploy a commit built by CI.

```bash
scripts/install-monitoring.sh
scripts/deploy-local.sh <commit-sha>
```

To enable progressive delivery:

```bash
scripts/install-rollouts.sh
ROLLOUT=1 scripts/deploy-local.sh <commit-sha>
```

Replace `<commit-sha>` with an existing image tag produced by CI.

</details>

## Architecture

### Software delivery platform

```mermaid
flowchart TD
    A[Developer] --> B[GitHub Repository]
    B --> C[GitHub Actions]

    subgraph CI[Continuous Integration]
        C --> D[Lint and Tests]
        D --> E[Security Scanning]
        E --> F[Container Build]
        F --> G[Provenance and SBOM]
    end

    G --> H[Container Registry]
    G --> I[Deployment to kind]
    I --> J[Smoke Tests]

    subgraph GitOps[GitOps Delivery]
        K[Environment Configuration]
        K --> L[Argo CD ApplicationSet]
        L --> M[Development]
        L --> N[Staging]
        L --> O[Production Configuration]
    end

    B --> K
    H --> P[Admission Verification]
    M --> P
    N --> P
    P --> Q[Argo Rollouts]

    Q --> R[Canary Analysis]
    R -->|Healthy| S[Promote]
    R -->|Unhealthy| T[Abort]
```

Environment configuration is version-controlled in Git. Promotion
changes are validated through CI, and Argo CD reconciles the declared
state with the cluster.

Production configuration is rendered and tested in CI. A persistent
production environment has not been deployed.

### Runtime architecture

```mermaid
flowchart TB
    A[Client] --> B[Kubernetes Ingress]
    B --> C[React / Nginx]
    B --> D[FastAPI Service]

    subgraph Kubernetes
        D --> E[Stable Pods]
        D --> F[Canary Pods]

        E --> G[(PostgreSQL Primary)]
        F --> G

        G -->|Replication| H[(PostgreSQL Replica)]
        G -->|WAL Archive| I[Object Storage]

        J[CloudNativePG] --> G
        J --> H
    end

    subgraph Observability
        K[Prometheus]
        L[Loki]
        M[Tempo]
        N[Grafana]
    end

    E --> K
    F --> K
    E --> L
    F --> L
    E --> M
    F --> M

    K --> N
    L --> N
    M --> N
```

The runtime architecture combines progressive delivery,
operator-managed PostgreSQL, application-level telemetry, and
Kubernetes network policies.

## CI/CD pipeline

Each application change passes through automated quality and security
checks before deployment to an ephemeral Kubernetes environment.

```mermaid
flowchart LR
    A[Git Push] --> B[Lint and Test]
    B --> C[Security Gates]
    C --> D[Build Images]
    D --> E[Sign and Attest]
    E --> F[Verify Artifacts]
    F --> G[Deploy to kind]
    G --> H[Smoke Test]
```

![GitHub Actions pipeline](docs/evidence/github-actions-run.png)

| Stage | Checks |
|---|---|
| Code quality | Linting, automated tests, coverage enforcement |
| Dependencies | Dependency audits and secret scanning |
| Infrastructure | Terraform and Helm static analysis |
| Containers | Trivy vulnerability scanning |
| Supply chain | Signed build provenance and SBOM verification |
| Deployment | Commit-tagged images deployed to Kubernetes |
| Validation | Post-deployment smoke tests |

**Median delivery time:** 214 seconds from push to deployment, over 15
pushes to `main` (range 146 to 245).

Documentation-only changes skip expensive pipeline stages.

[Pipeline workflow](.github/workflows/ci-cd.yml) ·
[CI performance analysis](docs/engineering/ci-speed.md)

## GitOps and environment promotion

CampusSlot uses Argo CD ApplicationSet to manage environment-specific
Helm configuration stored in Git.

```mermaid
flowchart LR
    A[Commit SHA] --> B[Development]
    B -->|Promotion PR| C[Staging]
    C -.->|Promotion PR| D[Production Configuration]
```

![Argo CD application](docs/evidence/argocd-application.png)

### Validation results

| Experiment | Outcome |
|---|---|
| Deploy a build to development | 62 seconds |
| Promote the build to staging | 35 seconds after promotion |
| Attempt to skip development | Rejected by promotion rules |
| Manually change declared replica count | Reconciled in 2 seconds |
| Delete a managed Kubernetes Service | Recreated in 2 seconds |

The experiments also exposed a limitation. A manually added environment
variable remained present while Argo CD reported the application as
synced. The field was absent from the desired configuration.

[Environment promotion and drift analysis](docs/engineering/environments-and-promotion.md)

## Reliability experiments

### 1. Canary deployment vs. standard deployment

What happens when a release passes readiness checks but starts returning
errors under traffic?

The same faulty release, configured to fail approximately 30% of its
requests, was deployed using two strategies.

| Metric | Standard Deployment | Canary Rollout |
|---|---:|---:|
| Total requests | 1,800 | 1,800 |
| Failed requests | 535 | 27 |
| Failure rate | 29.72% | 1.50% |
| Maximum faulty traffic exposure | 100% | 10% |
| Automated analysis | No | Yes |

**Result — approximately 95% fewer failed requests.**

Argo Rollouts monitored the canary's own error ratio and aborted
the release after 78.7 seconds, while it was receiving 10% of traffic.

![Canary deployment comparison](docs/evidence/v2/img/canary-vs-deployment.png)

The first experiment exposed a configuration issue. The initial pause
was shorter than the analysis window, allowing the faulty release to
reach 50% of traffic before termination.

Increasing the pause duration allowed the analysis to complete before
the next promotion step.

[Canary experiment and configuration](docs/engineering/canary-releases.md)

### 2. PostgreSQL failover

CloudNativePG manages a PostgreSQL primary and replica.

During the experiment, the primary was terminated while the application
continued submitting booking requests.

![Database failover under active writes](docs/evidence/v2/img/database-failover.png)

| Measurement | Result |
|---|---:|
| Failover experiments | 4 |
| Acknowledged writes | 961 |
| Acknowledged writes lost | **0** |
| Approximate replica promotion time | 20 s |

Both synchronous and asynchronous configurations retained all
acknowledged writes under the tested workload. These experiments
could not establish a durability difference between the two modes.

[Database reliability experiments](docs/engineering/database-reliability.md)

### 3. Point-in-time recovery

PostgreSQL write-ahead logs are archived to object storage, enabling
recovery to a selected point in time.

The recovery drill deliberately deleted all bookings and restored a
separate cluster to the moment before deletion.

![PostgreSQL point-in-time recovery](docs/evidence/v2/img/point-in-time-recovery.png)

| Measurement | Result |
|---|---:|
| Expected rows | 709 |
| Recovered rows | 709 |
| Recovery duration | 53 seconds |
| Missing rows | **0** |

[Backup and recovery documentation](docs/engineering/database-reliability.md)

### 4. Graceful shutdown

Rolling updates initially caused occasional request failures when
terminating pods were still receiving traffic.

An eight-second `preStop` delay was introduced to allow traffic
routing changes to propagate.

| Configuration | Observed outcome |
|---|---|
| Before `preStop` | 8/8 runs lost one or two requests |
| After `preStop` | 6/6 runs completed without request loss |

[Resilience experiment](docs/engineering/resilience.md)

## Security

### Software supply chain

Container images are associated with immutable commit identifiers,
signed build provenance, and software bills of materials (SBOMs).

Verification takes place during CI and again through Kubernetes
admission policies.

| Control | Implementation |
|---|---|
| Container vulnerability scanning | Trivy |
| Build provenance | Signed attestations |
| Dependency inventory | SBOM |
| Artifact verification | CI and Kyverno |
| Registry restrictions | Kubernetes CEL policies |
| Image tag restrictions | Reject `latest` and untagged images |

Admission tests verified that an image built before attestations
existed was rejected, while an attested image was accepted.

[Supply chain security](docs/engineering/supply-chain.md)

### Network isolation

Default-deny Kubernetes NetworkPolicies restrict communication between
components. Explicit rules permit required application and monitoring
traffic.

![Network policy verification](docs/evidence/v2/img/network-policy.png)

| Connectivity test | Result |
|---|---:|
| Expected outcomes before policies | 2 / 6 |
| Expected outcomes after policies | **6 / 6** |
| Unauthorized connections blocked | 4 / 4 |
| Required connections allowed | 2 / 2 |

[Admission and network policies](docs/engineering/admission-and-network-policy.md)

## Observability

CampusSlot correlates metrics, distributed traces, and application
logs through shared trace identifiers.

| Signal | Technology |
|---|---|
| Metrics | Prometheus |
| Logs | Loki |
| Traces | Tempo |
| Telemetry collection | Grafana Alloy |
| Visualization | Grafana |
| Alerting | Prometheus rules and SLO burn rates |

![Grafana dashboard](docs/evidence/grafana-dashboard-with-logs.png)

### Investigating a slow request

A controlled latency experiment followed a single request through
three observability signals.

```mermaid
flowchart LR
    A[Latency SLO Breach] --> B[Prometheus]
    B --> C[Tempo Trace]
    C --> D[Application Span]
    C --> E[Database Span]
    D --> F[Loki Logs]
```

![Metrics to traces to logs](docs/evidence/v2/img/trace-chain.png)

The request took 415 ms. Trace analysis showed that 412 ms were
spent outside PostgreSQL, narrowing the investigation to application
processing.

### Alert validation

Two service-level objectives are monitored using burn-rate alerts,
with a documented runbook for each alert.

| Measurement | Result |
|---|---:|
| Alert firing time during fault injection | 185 s |
| Alert resolution after recovery | 52 s |

<details>
<summary><strong>View the firing alert</strong></summary>

![Prometheus alert](docs/evidence/alert-firing.png)

</details>

### Tracing overhead

Full trace sampling increased p95 latency by **53–61%** under saturation,
significantly exceeding the original estimate.

Tracing remains disabled by default pending further optimization.

[Linked telemetry experiment](docs/engineering/linked-signals.md) ·
[SLO design](docs/engineering/slo.md) ·
[Alert runbooks](docs/runbooks/README.md)

## Game day

Six failure scenarios were executed under continuous load to validate
the platform's recovery mechanisms.

Each experiment started with a documented hypothesis and defined
success criteria.

| Failure scenario | Behavior under test | Result |
|---|---|:---:|
| Backend pod termination | Application recovery | ✅ |
| Database pod deletion | Operator reconciliation | ✅ |
| PostgreSQL primary termination | Replica promotion and write durability | ✅ |
| Faulty release | Error-based canary termination | ✅ |
| Slow release | Latency-based canary termination | ✅ |
| Node drain | Workload rescheduling | ✅ |

**All six scenarios passed. No acknowledged writes were lost during
the game day.**

The drill harness also underwent validation. An early version reported
a recovery time of 0.1 seconds because it counted a terminating pod as
available. The measurement was corrected before the final run.

[Game day report](docs/engineering/game-day.md) ·
[Recorded evidence](docs/evidence/v2/) ·
[Run the experiments](docs/v2/RUNNING-THE-DRILLS.md)

## Infrastructure as Code

Terraform provisions AWS networking and a managed Kubernetes cluster.

| Resource area | Technology |
|---|---|
| Cloud infrastructure | AWS |
| Infrastructure provisioning | Terraform |
| Networking | Amazon VPC |
| Managed Kubernetes | Amazon EKS |
| Local Kubernetes | Minikube |
| Ephemeral CI clusters | kind |
| Application packaging | Helm |

<details>
<summary><strong>View Terraform provisioning evidence</strong></summary>

![Terraform creating AWS infrastructure](docs/evidence/terminal-terraform-apply2-transcript.png)

</details>

A short-lived AWS environment was provisioned and destroyed to validate
the infrastructure configuration.

- 48 resources provisioned.
- EKS cluster successfully created.
- Infrastructure destroyed after validation.
- Approximately $0.06 in reported AWS charges.

The EKS environment was used for infrastructure validation only.
Application reliability experiments ran on kind clusters.

[Terraform configuration](terraform/) ·
[Provisioning walkthrough](docs/build-log.md#12-terraform)

## Application correctness

The booking application enforces a central invariant.

> Two confirmed bookings for the same room must never overlap.

The invariant is protected through three layers:

1. Request validation.
2. Application-level conflict detection.
3. A PostgreSQL exclusion constraint using `tstzrange`.

The database constraint protects against concurrent requests that
pass the application-level check at the same time.

A PostgreSQL integration test submits conflicting reservations
concurrently and verifies that exactly one booking succeeds.

### Database query performance

A range index was introduced to improve overlap detection as the
booking table grows.

| Measurement | Result |
|---|---:|
| Dataset range | 1,000–200,000 rows |
| Pages read before optimization at scale | 2,469 |
| Pages read with the range index | 30 |

[Database scaling experiment](docs/engineering/data-scale.md)

## Tech stack

| Category | Technologies |
|---|---|
| Backend | Python, FastAPI, Alembic |
| Frontend | React 19, Vite, Nginx |
| Database | PostgreSQL, CloudNativePG |
| Containers | Docker, Docker Compose |
| Orchestration | Kubernetes, Helm, kind, Minikube |
| CI/CD | GitHub Actions |
| GitOps | Argo CD, ApplicationSet |
| Progressive delivery | Argo Rollouts |
| Infrastructure | Terraform, AWS EKS, VPC |
| Security | Trivy, Kyverno, CEL, NetworkPolicies |
| Observability | Prometheus, Grafana, Loki, Tempo, Alloy |

## Testing

The repository includes application tests, PostgreSQL integration
tests, infrastructure checks, and failure experiment validation.

| Test suite | Coverage |
|---|---|
| Backend | 108 tests with an 85% coverage threshold |
| PostgreSQL | 12 integration tests |
| Frontend | 22 tests |
| Deployment tooling | 57 promotion and game day tests |
| Reliability | 6 game day scenarios |

### Backend

```bash
cd backend
pip install -r requirements-dev.txt
pytest --cov=app --cov-fail-under=85
```

### PostgreSQL integration tests

From the backend directory, configure a dedicated test database.

```bash
export POSTGRES_TEST_URL=postgresql+psycopg://user:password@localhost:5432/campusslot_test
pytest -m postgres
```

### Frontend

From the repository root:

```bash
cd frontend
npm ci
npm test
```

### Infrastructure tooling

From the repository root:

```bash
python -m unittest discover -s scripts/tests
```

### Reliability experiments

The failure experiments are implemented as scripts and GitHub Actions
workflows that create temporary Kubernetes clusters and record the
results as artifacts.

| Phase | Experiment |
|---|---|
| 1 | Canary deployments |
| 2 | Admission and network policies |
| 3 | Database reliability |
| 4 | Linked observability signals |
| 5 | GitOps environment promotion |
| 6 | Multi-scenario game day |

[Drill workflow](.github/workflows/drills.yml) ·
[Execution guide](docs/v2/RUNNING-THE-DRILLS.md)

## Repository structure

```text
campusslot/
├── backend/          FastAPI application, migrations and tests
├── frontend/         React application and Nginx configuration
├── helm/             Kubernetes application charts
├── gitops/           Environment values and Argo CD configuration
├── terraform/        AWS VPC and EKS infrastructure
├── policies/         Admission and artifact verification policies
├── monitoring/       Dashboards and telemetry configuration
├── scripts/          Deployment tools and reliability experiments
├── ci/               CI cluster configuration
├── k8s/              Kubernetes resources and namespaces
├── docs/
│   ├── adr/          Architecture decision records
│   ├── engineering/  Experiments and technical analysis
│   ├── evidence/     Screenshots and recorded transcripts
│   ├── runbooks/     Alert investigation procedures
│   └── v2/           Reliability experiment plans
└── .github/          CI/CD and drill workflows
```

## Documentation

| Resource | Description |
|---|---|
| [Build log](docs/build-log.md) | End-to-end implementation walkthrough |
| [Architecture decisions](docs/adr/README.md) | 21 decisions, alternatives, and consequences |
| [Engineering reports](docs/engineering/) | Measured experiments and technical findings |
| [Canary releases](docs/engineering/canary-releases.md) | Automated release analysis |
| [Database reliability](docs/engineering/database-reliability.md) | Failover and point-in-time recovery |
| [Supply chain](docs/engineering/supply-chain.md) | Artifact provenance and verification |
| [GitOps](docs/engineering/environments-and-promotion.md) | Environment promotion and drift detection |
| [Observability](docs/engineering/linked-signals.md) | Metrics, logs, and trace correlation |
| [Game day](docs/engineering/game-day.md) | Integrated failure experiments |
| [Runbooks](docs/runbooks/README.md) | Alert response procedures |
| [Evidence](docs/evidence/v2/) | Original experiment transcripts |

## Scope and limitations

CampusSlot is a portfolio and infrastructure engineering project.
It has no live production users.

- Reliability experiments ran on shared GitHub-hosted runners using
  ephemeral kind clusters with local storage.
- The results demonstrate behavior under the tested conditions.
  They do not establish production capacity or availability guarantees.
- Production configuration is validated in CI but has not been deployed.
- The automated promotion PR workflow has not yet been exercised.
- The AWS EKS cluster was short-lived and carried no application workload.
- Sign-in is [optional](docs/adr/0021-sign-in-at-the-ingress-permissions-in-the-application.md)
  and off by default, and has not been run with a real identity provider.
  Without it, the application must not be exposed to the internet.
- The ingress controller, ingress-nginx, is retired and gets no more
  security fixes ([what a replacement takes](docs/engineering/ingress-controller.md)).
- The lost-write counts come from an older version of the check, which
  could not have reported a write hidden behind an error. The check is
  fixed, and the drills have not been repeated with it yet.
- Prometheus alerts have runbooks but no external notification delivery.
- Full-sampling tracing remains disabled by default due to its measured
  performance overhead.
- The current Kyverno policy API and single-binary Tempo chart require
  future migration.

## Project history

CampusSlot began as a DevOps and cloud engineering capstone project
covering application development, CI/CD, Terraform, Kubernetes,
monitoring, and GitOps.

The subsequent reliability engineering work introduced automated
canary analysis, database recovery, policy enforcement, linked
observability, and multi-scenario failure experiments.

[Original capstone](https://github.com/Ujjwaljain16/campusslot/tree/v1.0-capstone) ·
[Course materials](docs/course/) ·
[Engineering evolution](docs/build-log.md)

---

<div align="center">

Built by [Ujjwal Jain](https://github.com/Ujjwaljain16)

</div>
