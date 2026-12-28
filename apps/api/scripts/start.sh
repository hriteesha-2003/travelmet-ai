#!/bin/sh
# The API image's start command (ADR 0075). With RUN_WORKER=true the planning worker runs
# beside the API in the same container, for hosts whose free plan has no background
# workers (Render). It is restarted if it exits; the container lives as long as the API.
set -eu
if [ "${RUN_WORKER:-false}" = "true" ]; then
  (
    while true; do
      arq app.workers.settings.WorkerSettings || true
      echo '{"level": "WARNING", "message": "worker_exited; restarting in 5 s"}' >&2
      sleep 5
    done
  ) &
fi
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
