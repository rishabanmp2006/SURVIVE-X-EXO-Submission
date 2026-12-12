#!/usr/bin/env bash
# Install a staged host release, retaining the last running code and service.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then
  echo "Run this staged script with sudo over USB/ADB." >&2
  exit 1
fi
source_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
app=/home/arduino/survive-x-exo-v2
backups=/home/arduino/survive-x-exo-v2-backups
backup="$backups/host-$(date +%Y%m%d_%H%M%S)-$$"
helper="$source_dir/deploy/unoq/bundle_code.py"
unit=/etc/systemd/system/exo-v2.service

python3 "$helper" backup "$source_dir" "$app" "$backup"
cp -a "$helper" "$backup/bundle_code.py"
if [ -f "$unit" ]; then cp -a "$unit" "$backup/exo-v2.service"; fi
if systemctl is-active --quiet exo-v2.service; then touch "$backup/active"; fi
if systemctl is-enabled --quiet exo-v2.service; then touch "$backup/enabled"; fi
cp -a "$source_dir/deploy/unoq/rollback_host_v2.sh" "$backup/rollback_host_v2.sh"
ln -sfn "$backup" "$backups/latest-host"

recover() {
  rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "Host activation failed. Restoring the prior release." >&2
    bash "$backup/rollback_host_v2.sh" "$backup"
  fi
  exit "$rc"
}
trap recover EXIT
systemctl stop exo-v2.service
python3 "$helper" apply "$source_dir" "$app" "$backup"
bash "$app/deploy/unoq/deploy_v2_unoq.sh" --skip-firmware
for _ in {1..20}; do
  if runuser -u arduino -- "$app/.venv/bin/python" -c \
    'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8765/health", timeout=1).close()' 2>/dev/null; then
    echo "Mission Control health check passed. Rollback: $backup/rollback_host_v2.sh"
    trap - EXIT
    exit 0
  fi
  sleep 1
done
exit 1
