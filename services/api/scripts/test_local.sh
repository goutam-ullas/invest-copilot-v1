#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${ROOT_DIR}/.venv"
PY_BIN="${VENV_DIR}/bin/python"

cd "${ROOT_DIR}"

if [[ ! -x "${PY_BIN}" ]]; then
  python3 -m venv "${VENV_DIR}"
fi

# If venv entrypoints are stale (repo moved), recreate in place.
if ! "${PY_BIN}" -c "import sys; print(sys.executable)" >/dev/null 2>&1; then
  python3 -m venv --clear "${VENV_DIR}"
fi

"${PY_BIN}" -m pip install --upgrade pip setuptools wheel >/dev/null
"${PY_BIN}" -m pip install -r requirements.txt >/dev/null

PYTHONPATH=. "${VENV_DIR}/bin/pytest" -q "$@"
