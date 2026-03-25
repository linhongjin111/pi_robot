#!/usr/bin/env bash

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_DIR="${PROJECT_ROOT}/skills/robot-control"
TARGET_DIR="${HOME}/.openclaw/skills/robot-control"

if [[ ! -d "${SOURCE_DIR}" ]]; then
  echo "source skill directory not found: ${SOURCE_DIR}" >&2
  exit 1
fi

if [[ -L "${TARGET_DIR}" ]]; then
  rm "${TARGET_DIR}"
fi

mkdir -p "${TARGET_DIR}"
cp -a "${SOURCE_DIR}/." "${TARGET_DIR}/"

echo "synced robot-control skill to ${TARGET_DIR}"
