#!/bin/bash

# shellcheck disable=SC2164
# shellcheck disable=SC2034

# shellcheck disable=SC2046
set -euo pipefail
# shellcheck disable=SC2012

RUNS_DIR="../front_end/runs"

command -v jq >/dev/null || { echo "[ERR] jq not found" >&2; exit 127; }

LATEST_RUN="$(ls -1d "${RUNS_DIR}"/run-* 2>/dev/null | sort | tail -n 1 || true)"
[ -n "${LATEST_RUN}" ] || { echo "[ERR] no run-* under ${RUNS_DIR}" >&2; exit 1; }

THREADS="$(jq -r '.process_num' "${LATEST_RUN}/config.json")"
[[ "${THREADS}" =~ ^[0-9]+$ ]] || { echo "[ERR] invalid thread_num: ${THREADS}" >&2; exit 1; }

RUNNER_CALLER_NAME="this.sh" bash "../back_end/stand_alone.sh" "${THREADS}" "$LATEST_RUN"
