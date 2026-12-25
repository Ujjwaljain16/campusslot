# ADR 0003: Separate liveness from readiness

Status: accepted

## Context

A single health endpoint that checks the database makes every pod restart during a database outage, which turns a short outage into a longer one. A single endpoint that ignores the database sends traffic to pods that cannot serve it.

## Options considered

- One `/health` endpoint for everything.
- Liveness without a dependency check, readiness with one.

## Decision

`/health` never touches the database and is used for the startup and liveness probes. `/ready` checks the database and that the schema has been migrated, and only the readiness probe uses it.

## Consequences

- A database outage removes pods from the Service without restarting them. Troubleshooting lab 4 shows the pod running and not ready, and the same wrong database address in lab 3 shows the opposite behaviour when the process exits.
- Traffic cannot reach a pod before the migration Job has finished. `/ready` compares the revision of the database with the newest migration of the build, so this also holds for an upgrade and not only for an empty database. A revision that the build does not know comes from a newer build and counts as ready, or a rolling update would take the old pods out of service and a rollback would never become ready.
- "Never touches the database" was not enough. The endpoint was an ordinary function, which FastAPI runs in the same pool of worker threads as the requests. A database that hangs, instead of refusing connections, held every thread, and `/health` timed out after 19 s. It is `async` now and needs no thread, and the connections have timeouts, so a request gives up after seconds.

## What I would do in production

The same split, plus a `preStop` delay so that in-flight requests finish during rollouts.
