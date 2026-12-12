#!/usr/bin/env bash
# ==============================================================================
# SURVIVE-X: EXO V2 — UNO Q Rollback Script
# Stops exo-v2.service and restores prior service activation state.
# ==============================================================================
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run via sudo: sudo bash $0 [backup_dir]" >&2
  exit 1
fi

BACKUP_DIR="${1:-/home/arduino/survive-x-exo-v2-backups/latest}"
if [ -L "$BACKUP_DIR" ]; then
  BACKUP_DIR="$(readlink -f "$BACKUP_DIR")"
fi

echo "=== SURVIVE-X: EXO V2 Rollback ==="
systemctl stop exo-v2.service 2>/dev/null || true
systemctl disable exo-v2.service 2>/dev/null || true

if [ -f "$BACKUP_DIR/service_state.env" ]; then
  # shellcheck disable=SC1090
  source "$BACKUP_DIR/service_state.env"
  for u in ${ENABLED_CONFLICTS:-}; do
    systemctl enable "$u" 2>/dev/null || true
  done
  systemctl daemon-reload
  for u in ${ACTIVE_CONFLICTS:-}; do
    echo "Restoring active service: $u"
    systemctl start "$u" 2>/dev/null || true
  done
else
  echo "[WARN] No service_state.env found at $BACKUP_DIR; exo-v2.service stopped and disabled."
fi

echo "=== EXO V2 ROLLBACK COMPLETE ==="
