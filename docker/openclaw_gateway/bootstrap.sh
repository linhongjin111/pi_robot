#!/usr/bin/env bash

set -euo pipefail

STATE_DIR="${OPENCLAW_STATE_DIR:-${OPENCLAW_HOME:-/var/lib/openclaw}}"
mkdir -p "${STATE_DIR}"

if [[ -n "${DEEPSEEK_API_KEY:-}" ]]; then
  python3 - "${STATE_DIR}/.env" <<'PY'
import os
import sys
from pathlib import Path

path = Path(sys.argv[1])
entries: dict[str, str] = {}

if path.exists():
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        entries[key.strip()] = value

entries["DEEPSEEK_API_KEY"] = os.environ["DEEPSEEK_API_KEY"]
content = "".join(f"{key}={value}\n" for key, value in sorted(entries.items()))
path.write_text(content, encoding="utf-8")
path.chmod(0o600)
PY
fi

if [[ -n "${OPENCLAW_PRIMARY_MODEL:-}" ]]; then
  openclaw config set \
    agents.defaults.model.primary \
    "\"${OPENCLAW_PRIMARY_MODEL}\"" \
    --strict-json >/dev/null
fi

openclaw config validate >/dev/null

exec "$@"
