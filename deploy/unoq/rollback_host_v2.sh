#!/usr/bin/env bash
set -euo pipefail
app=/home/arduino/survive-x-exo-v2
backup="$(readlink -f "${1:-/home/arduino/survive-x-exo-v2-backups/latest-host}")"
unit=/etc/systemd/system/exo-v2.service
test -f "$backup/bundle.json"
systemctl stop exo-v2.service 2>/dev/null || true
systemctl disable exo-v2.service 2>/dev/null || true
python3 "$backup/bundle_code.py" rollback "$backup" "$app" "$backup"
if [ -f "$backup/exo-v2.service" ]; then
  cp -a "$backup/exo-v2.service" "$unit"
else
  rm -f "$unit"
fi
systemctl daemon-reload
if [ -f "$backup/enabled" ]; then systemctl enable exo-v2.service; fi
if [ -f "$backup/active" ]; then systemctl start exo-v2.service; fi
echo "Prior host code and unit restored. Mission state was retained."
