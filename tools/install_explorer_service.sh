#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
root=$(pwd -P)
unit=researcher-explorer.service

if (( EUID == 0 )); then
    echo 'Run as the account that owns the checkout. The installer invokes sudo when needed.' >&2
    exit 1
fi
# Only interpolate simple absolute paths into the system unit.
if [[ ! $root =~ ^/[a-zA-Z0-9_./-]+$ ]]; then
    echo 'Use a checkout path containing only letters, digits, slash, dot, underscore and hyphen.' >&2
    exit 1
fi
command -v systemctl >/dev/null || { echo 'This installer requires systemd.' >&2; exit 1; }
./tools/start_explorer.sh --check

tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
cat > "$tmp" <<UNIT
[Unit]
Description=Researcher Explorer
Wants=network-online.target
After=network-online.target
RequiresMountsFor=$root

[Service]
Type=exec
User=$(id -u)
WorkingDirectory=$root
EnvironmentFile=-$root/.env.explorer
ExecStart=$root/tools/start_explorer.sh --foreground
Restart=always
RestartSec=5
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
UNIT

sudo install -m 0644 "$tmp" "/etc/systemd/system/$unit"
sudo systemctl daemon-reload
sudo systemctl enable "$unit"
sudo systemctl restart "$unit"
sudo systemctl --no-pager status "$unit"
