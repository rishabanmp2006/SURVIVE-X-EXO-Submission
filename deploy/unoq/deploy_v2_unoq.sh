#!/usr/bin/env bash
# ==============================================================================
# SURVIVE-X: EXO V2 — Consolidated UNO Q Deployment Entry Point
# Target: Arduino UNO Q (ARM64 Debian 13 + STM32U585 MCU)
# Directory: /home/arduino/survive-x-exo-v2
#
# Non-destructive: preserves existing /home/arduino/survive-x-exo,
# /home/arduino/exo-storage, model weights, and retained calibrations.
# ==============================================================================
set -euo pipefail

APP_DIR="${EXO_V2_DIR:-/home/arduino/survive-x-exo-v2}"
BACKUP_ROOT="/home/arduino/survive-x-exo-v2-backups"
STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="$BACKUP_ROOT/$STAMP"
LLAMA_SERVER="${EXO_LLAMA_SERVER:-/home/arduino/llama.cpp/build/bin/llama-server}"
EXISTING_MODEL="/home/arduino/exo-stage8a/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf"
RETAINED_CAL_DIR="/home/arduino/exo-stage8a/retained/calibration"
ETC_CAL_DIR="/etc/exo/calibration"
ARDUINO_LIBS="${ARDUINO_LIBS:-/home/arduino/Arduino/libraries}"
FW_BUILD_DIR="$APP_DIR/build/unoq_sketch"

PREFLIGHT_ONLY=0
SKIP_FIRMWARE=0
NO_SERVICE=0

for arg in "$@"; do
  case "$arg" in
    --preflight-only) PREFLIGHT_ONLY=1 ;;
    --skip-firmware) SKIP_FIRMWARE=1 ;;
    --no-service) NO_SERVICE=1 ;;
    -h|--help)
      echo "Usage: $0 [--preflight-only] [--skip-firmware] [--no-service]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

run_as_arduino() {
  if [ "$(id -un)" = "arduino" ]; then
    "$@"
  else
    runuser -u arduino -- "$@"
  fi
}

echo "=== SURVIVE-X: EXO V2 Consolidated UNO Q Deployment ==="
echo "App dir: $APP_DIR"

# 1. Architecture & Storage Preflight
ARCH="$(uname -m)"
if [ "$ARCH" != "aarch64" ]; then
  echo "[FAIL] Unsupported architecture: $ARCH (expected aarch64)" >&2
  exit 1
fi
AVAIL_KB="$(df -Pk /home/arduino | awk 'NR==2 {print $4}')"
if [ "${AVAIL_KB:-0}" -lt 524288 ]; then
  echo "[FAIL] Insufficient free storage on /home/arduino: ${AVAIL_KB} KB" >&2
  exit 1
fi
echo "[PASS] Arch=$ARCH, /home/arduino free=${AVAIL_KB} KB"

if [ ! -d "$APP_DIR" ] || [ ! -f "$APP_DIR/unoq_app.py" ]; then
  echo "[FAIL] V2 bundle missing at $APP_DIR" >&2
  exit 1
fi

# 2. Check Arduino Router & Permissions
if ! id -Gn arduino | grep -qw "arduino-router"; then
  echo "[FAIL] User 'arduino' is not in 'arduino-router' group" >&2
  exit 1
fi
if systemctl is-active --quiet arduino-router.service; then
  echo "[PASS] arduino-router.service active"
else
  echo "[WARN] arduino-router.service is not active"
fi
if [ -S /var/run/arduino-router.sock ]; then
  echo "[PASS] /var/run/arduino-router.sock present"
else
  echo "[WARN] /var/run/arduino-router.sock not present yet"
fi

# 3. Detect Conflicting Services (Display / Router Ownership)
CONFLICT_UNITS=(exo-handheld.service exo-backend.service exo-backend-unlock.path survivex.service)
ACTIVE_CONFLICTS=()
ENABLED_CONFLICTS=()
for u in "${CONFLICT_UNITS[@]}"; do
  if systemctl is-active --quiet "$u" 2>/dev/null; then
    ACTIVE_CONFLICTS+=("$u")
  fi
  if systemctl is-enabled --quiet "$u" 2>/dev/null; then
    ENABLED_CONFLICTS+=("$u")
  fi
done
echo "[INFO] Active conflicting services: ${ACTIVE_CONFLICTS[*]:-none}"
echo "[INFO] Enabled conflicting services: ${ENABLED_CONFLICTS[*]:-none}"

# 4. Link Existing Model & Preserve Calibration Data (No Duplication)
mkdir -p "$APP_DIR/models" "$APP_DIR/calibration" "$APP_DIR/logs"
MODEL_TARGET="$APP_DIR/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf"
if [ ! -e "$MODEL_TARGET" ]; then
  if [ -f "$EXISTING_MODEL" ]; then
    ln -sfn "$EXISTING_MODEL" "$MODEL_TARGET"
    echo "[PASS] Linked existing model: $MODEL_TARGET -> $EXISTING_MODEL"
  elif [ -f "/home/arduino/survive-x-exo/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf" ]; then
    ln -sfn "/home/arduino/survive-x-exo/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf" "$MODEL_TARGET"
    echo "[PASS] Linked existing model from survive-x-exo"
  else
    echo "[FAIL] LFM2.5-1.2B-Instruct-Q4_K_M.gguf not found on UNO Q" >&2
    exit 1
  fi
fi

for cal in bench_compass_cal.json touch_cal_v612.json joy_cal.json; do
  DST_CAL="$APP_DIR/calibration/$cal"
  if [ ! -f "$DST_CAL" ]; then
    if [ -f "$RETAINED_CAL_DIR/$cal" ]; then
      cp -f "$RETAINED_CAL_DIR/$cal" "$DST_CAL"
      echo "[PASS] Preserved board calibration: $cal (from retained)"
    elif [ -f "$ETC_CAL_DIR/$cal" ]; then
      cp -f "$ETC_CAL_DIR/$cal" "$DST_CAL"
      echo "[PASS] Preserved board calibration: $cal (from /etc/exo/calibration)"
    elif [ -f "$APP_DIR/$cal" ]; then
      cp -f "$APP_DIR/$cal" "$DST_CAL"
      echo "[WARN] Using repository fallback calibration for $cal"
    else
      echo "[FAIL] Missing required calibration file: $cal" >&2
      exit 1
    fi
  fi
done
if [ "$(id -u)" -eq 0 ]; then
  chown -R arduino:arduino "$APP_DIR"
  chmod 0640 "$APP_DIR"/calibration/*.json
fi

# 5. Native UNO Q Virtual Environment & Verified Module Imports (Guarding against 203/EXEC)
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  echo "[STEP] Creating native ARM64 .venv in $APP_DIR/.venv..."
  run_as_arduino python3 -m venv "$APP_DIR/.venv"
fi

# Verify or install dependencies (Pillow + arduino-router-bridge)
if ! run_as_arduino "$APP_DIR/.venv/bin/python" -c "import PIL" 2>/dev/null; then
  echo "[STEP] Installing Pillow into .venv..."
  run_as_arduino "$APP_DIR/.venv/bin/pip" install --quiet pillow || true
fi

if ! run_as_arduino "$APP_DIR/.venv/bin/python" -c "from arduino.router_bridge import Bridge" 2>/dev/null; then
  echo "[STEP] Installing arduino-router-bridge into .venv..."
  if ! run_as_arduino "$APP_DIR/.venv/bin/pip" install --quiet arduino-router-bridge==0.5.2 2>/dev/null; then
    # Offline fallback: copy pure-python arduino/msgpack packages from existing board venv if available
    SITE_DST="$(run_as_arduino "$APP_DIR/.venv/bin/python" -c 'import site; print(site.getsitepackages()[0])')"
    for cand in /opt/survive-x-exo/.venv/lib/python*/site-packages /home/arduino/SURVIVE-X/.venv/lib/python*/site-packages; do
      if [ -d "$cand/arduino/router_bridge" ]; then
        echo "[INFO] Copying offline router_bridge packages from $cand..."
        cp -a "$cand"/arduino* "$SITE_DST"/ 2>/dev/null || true
        cp -a "$cand"/msgpack* "$SITE_DST"/ 2>/dev/null || true
        break
      fi
    done
  fi
fi

# Strictly verify Python executable, module imports, and unoq_app.py --check as arduino
run_as_arduino env PYTHONPATH="$APP_DIR" "$APP_DIR/.venv/bin/python" - <<'PY'
import sys
from pathlib import Path
from arduino.router_bridge import Bridge
import PIL
for mod in (
    "app", "unoq_app", "unoq_bridge", "handheld", "theme", "neon_wallpaper",
    "buzzer", "navigation", "hardware_sensors", "sensor_sources",
    "compass_calibration", "touch_calibration", "joystick_calibration",
    "journey", "places", "ai_worker", "chat", "exo_auth", "exo_retrieval", "exo_mission", "exo_store", "exo_systems", "exo_builder", "exo_web", "pypdf", "segno",
):
    __import__(mod)
print(f"[PASS] Python={sys.executable} ({sys.version.split()[0]}) imports verified")
PY

run_as_arduino "$APP_DIR/.venv/bin/python" "$APP_DIR/unoq_app.py" \
  --check \
  --model "$MODEL_TARGET" \
  --llama-server "$LLAMA_SERVER" \
  --database "$APP_DIR/places_bengaluru.db"

run_as_arduino "$APP_DIR/.venv/bin/python" "$APP_DIR/deploy/unoq/check_assets.py"

# 6. Compile STM32U585 Firmware Locally (no root required)
if [ "$SKIP_FIRMWARE" != "1" ]; then
  echo "[STEP] Compiling unoq_sketch for arduino:zephyr:unoq..."
  run_as_arduino mkdir -p "$FW_BUILD_DIR"
  run_as_arduino arduino-cli compile \
    --fqbn arduino:zephyr:unoq \
    --libraries "$ARDUINO_LIBS" \
    --output-dir "$FW_BUILD_DIR" \
    "$APP_DIR/unoq_sketch"
  echo "[PASS] Firmware compiled in $FW_BUILD_DIR"
fi

if [ "$PREFLIGHT_ONLY" = "1" ]; then
  echo "=== PREFLIGHT_ONLY PASSED (no system services or MCU flash modified) ==="
  exit 0
fi

# 7. Privileged System Integration (Backup + Conflict Stop + Firmware Upload + Systemd)
if [ "$(id -u)" -ne 0 ]; then
  echo "[ERROR] Privileged deployment requires root. Run ONE consolidated command:" >&2
  echo "  sudo bash $APP_DIR/deploy/unoq/deploy_v2_unoq.sh" >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR/systemd"
for unit in exo-v2.service "${CONFLICT_UNITS[@]}"; do
  if [ -f "/etc/systemd/system/$unit" ]; then
    cp -a "/etc/systemd/system/$unit" "$BACKUP_DIR/systemd/$unit"
  fi
done
{
  echo "TIMESTAMP=$STAMP"
  echo "ACTIVE_CONFLICTS=${ACTIVE_CONFLICTS[*]:-}"
  echo "ENABLED_CONFLICTS=${ENABLED_CONFLICTS[*]:-}"
} > "$BACKUP_DIR/service_state.env"
ln -sfn "$BACKUP_DIR" "$BACKUP_ROOT/latest"
echo "[PASS] Backup recorded at $BACKUP_DIR"

RESTORED_ON_ERROR=0
rollback_on_error() {
  local rc=$?
  if [ "$rc" -ne 0 ] && [ "$RESTORED_ON_ERROR" = "0" ]; then
    RESTORED_ON_ERROR=1
    echo "[RECOVERY] Deployment failed (exit $rc). Running rollback..." >&2
    bash "$APP_DIR/deploy/unoq/rollback_v2_unoq.sh" "$BACKUP_DIR" || true
  fi
  exit "$rc"
}
trap rollback_on_error EXIT

echo "[STEP] Stopping conflicting services cleanly..."
for u in "${CONFLICT_UNITS[@]}"; do
  systemctl stop "$u" 2>/dev/null || true
  systemctl disable "$u" 2>/dev/null || true
done

if [ "$SKIP_FIRMWARE" != "1" ]; then
  UPLOAD_PORT="${EXO_MCU_PORT:-}"
  if [ -z "$UPLOAD_PORT" ]; then
    UPLOAD_PORT="$(run_as_arduino arduino-cli board list 2>/dev/null | awk '/unoq|STM32|Arduino/ {print $1; exit}' || true)"
  fi
  if [ -z "$UPLOAD_PORT" ] && [ -e /dev/ttyHS1 ]; then
    UPLOAD_PORT="/dev/ttyHS1"
  fi
  echo "[STEP] Uploading proven SURVIVE-X firmware (port=${UPLOAD_PORT:-auto})..."
  if [ -n "$UPLOAD_PORT" ]; then
    run_as_arduino arduino-cli upload -p "$UPLOAD_PORT" --fqbn arduino:zephyr:unoq --input-dir "$FW_BUILD_DIR" "$APP_DIR/unoq_sketch"
  else
    run_as_arduino arduino-cli upload --fqbn arduino:zephyr:unoq --input-dir "$FW_BUILD_DIR" "$APP_DIR/unoq_sketch"
  fi
  sleep 2
fi

if [ "$NO_SERVICE" != "1" ]; then
  echo "[STEP] Installing and starting exo-v2.service..."
  install -m 0644 "$APP_DIR/deploy/unoq/exo-v2.service" /etc/systemd/system/exo-v2.service
  systemctl daemon-reload
  systemctl enable exo-v2.service
  systemctl restart exo-v2.service
  sleep 3
  systemctl is-active exo-v2.service
  echo "[INFO] Recent exo-v2.service journal:"
  journalctl -u exo-v2.service -n 15 --no-pager || true
fi

trap - EXIT
echo "=== EXO V2 DEPLOYMENT COMPLETE ==="
