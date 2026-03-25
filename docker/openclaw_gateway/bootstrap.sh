#!/usr/bin/env bash

set -euo pipefail

STATE_DIR="${OPENCLAW_STATE_DIR:-${OPENCLAW_HOME:-/var/lib/openclaw}}"
mkdir -p "${STATE_DIR}"

if [[ -n "${DEEPSEEK_API_KEY:-}" ]]; then
  node - "${STATE_DIR}/.env" <<'JS'
const fs = require("node:fs");
const path = process.argv[2];
const entries = new Map();

if (fs.existsSync(path)) {
  const content = fs.readFileSync(path, "utf8");
  for (const line of content.split(/\r?\n/)) {
    if (!line.includes("=")) {
      continue;
    }
    const idx = line.indexOf("=");
    const key = line.slice(0, idx).trim();
    const value = line.slice(idx + 1);
    entries.set(key, value);
  }
}

entries.set("DEEPSEEK_API_KEY", process.env.DEEPSEEK_API_KEY);
const rendered = Array.from(entries.entries())
  .sort(([lhs], [rhs]) => lhs.localeCompare(rhs))
  .map(([key, value]) => `${key}=${value}`)
  .join("\n");

fs.writeFileSync(path, `${rendered}\n`, { encoding: "utf8", mode: 0o600 });
fs.chmodSync(path, 0o600);
JS
fi

if [[ -n "${OPENCLAW_PRIMARY_MODEL:-}" ]]; then
  openclaw config set \
    agents.defaults.model.primary \
    "\"${OPENCLAW_PRIMARY_MODEL}\"" \
    --strict-json >/dev/null
fi

openclaw config validate >/dev/null

exec "$@"
