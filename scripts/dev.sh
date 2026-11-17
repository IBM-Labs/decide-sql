#!/usr/bin/env bash
# Run decide-sql from this checkout without installing it (uses $PYTHON, default python3).
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
exec "${PYTHON:-python3}" -m decide_sql.cli "$@"
