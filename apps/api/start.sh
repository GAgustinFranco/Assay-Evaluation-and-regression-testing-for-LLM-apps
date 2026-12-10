#!/bin/sh
# Hosted start (render.yaml): apply migrations, then serve on the port the host injects.
# A script because Render passes dockerCommand without shell quoting, so `sh -c "a && b"` breaks.
set -e
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
