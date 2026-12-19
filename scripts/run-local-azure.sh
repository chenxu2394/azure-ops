#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIRECTORY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
command -v python3 >/dev/null 2>&1 || { printf 'Install Python 3.10+ to run local Azure setup.\n' >&2; exit 1; }
exec python3 "${SCRIPT_DIRECTORY}/run_local_azure.py" "$@"
