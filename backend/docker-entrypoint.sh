#!/bin/sh
# Container entrypoint for the CampusSlot API.
#
# Docker Compose sets RUN_MIGRATIONS=true so one container applies the schema before serving.
# Kubernetes leaves it unset and runs migrations once, in a Helm hook Job, so that two replicas
# never try to migrate at the same time.
set -eu

if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
    # "alembic current" only connects and reads, so its failures are the ones worth waiting for. A
    # migration that fails is not repeated: it stops the container with its own error.
    attempt=0
    until out="$(alembic current 2>&1)"; do
        case "$out" in *"Can't locate revision"*) break ;; esac
        attempt=$((attempt + 1))
        if [ "$attempt" -ge 15 ]; then
            echo "$out" >&2
            echo "The database did not answer after $attempt attempts, giving up" >&2
            exit 1
        fi
        echo "Database not ready yet, retrying in 2 seconds ($attempt/15)"
        sleep 2
    done
    case "$out" in
        *"Can't locate revision"*) echo "The schema comes from a newer build, nothing to migrate" ;;
        *) echo "Applying database migrations"; alembic upgrade head ;;
    esac
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
