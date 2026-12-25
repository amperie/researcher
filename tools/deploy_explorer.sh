#!/usr/bin/env bash
# Deploy the current branch and retain local service configuration and data.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
branch=$(git symbolic-ref --short HEAD)
git diff --quiet && git diff --cached --quiet || { echo 'Commit or stash tracked edits before deploying.' >&2; exit 1; }
git pull --ff-only origin "$branch"
if [[ ! -x .venv/bin/python ]]; then python3.12 -m venv .venv; fi
if command -v uv >/dev/null; then
    uv pip install --python .venv/bin/python -e '.[graph]'
else
    .venv/bin/python -m ensurepip
    .venv/bin/python -m pip install -e '.[graph]'
fi
export PATH="$PWD/.venv/bin:$PATH"
npm ci --include=dev
npm run check:generated
npm run build:ui
# Explorer currently reads historical records in place. There is no database
# schema upgrade for this release.
./tools/install_explorer_service.sh
systemctl is-active --quiet researcher-explorer.service
url=${EXPLORER_HEALTH_URL:-http://127.0.0.1:8091/ui}
curl --fail --silent --show-error --retry 10 --retry-connrefused "$url" >/dev/null
