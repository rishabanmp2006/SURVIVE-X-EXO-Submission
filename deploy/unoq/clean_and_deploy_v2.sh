#!/usr/bin/env bash
# ==============================================================================
# SURVIVE-X: EXO V2 — Consolidated Clean Device Cutover + Stage 02 Deployment
# Target: Arduino UNO Q (ARM64 Debian 13 + STM32U585 MCU)
#
# Performs Part A (Clean UNO Q) + Part B (Stage 02 Lunar Interface Deploy)
# in ONE consolidated privileged invocation:
#   adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2/deploy/unoq/clean_and_deploy_v2.sh'
# ==============================================================================
set -euo pipefail

APP_DIR="${EXO_V2_DIR:-/home/arduino/survive-x-exo-v2}"
LLAMA_SERVER="${EXO_LLAMA_SERVER:-/home/arduino/llama.cpp/build/bin/llama-server}"
ARDUINO_LIBS="${ARDUINO_LIBS:-/home/arduino/Arduino/libraries}"
FW_BUILD_DIR="$APP_DIR/build/unoq_sketch"
MODEL_TARGET="$APP_DIR/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf"

if [ "$(id -u)" -ne 0 ]; then
  echo "[ERROR] Run this script as root via ONE consolidated command:" >&2
  echo "  sudo bash $APP_DIR/deploy/unoq/clean_and_deploy_v2.sh" >&2
  exit 1
fi

run_as_arduino() {
  runuser -u arduino -- "$@"
}

echo "=================================================================="
echo "SURVIVE-X: EXO V2 — Clean UNO Q Cutover & Stage 02 Deployment"
echo "=================================================================="
BEFORE_USED_KB="$(df -Pk /home/arduino | awk 'NR==2 {print $3}')"
BEFORE_AVAIL_KB="$(df -Pk /home/arduino | awk 'NR==2 {print $4}')"
echo "[BASELINE] Used=${BEFORE_USED_KB} KB, Avail=${BEFORE_AVAIL_KB} KB"
df -h / /home

# 1. Preserve board-exclusive assets BEFORE touching any legacy folder
echo ""
echo "[STEP 1/6] Preserving verified LFM model & board calibration files..."
mkdir -p "$APP_DIR/models" "$APP_DIR/calibration" "$APP_DIR/logs"

if [ -L "$MODEL_TARGET" ]; then
  RESOLVED_MODEL="$(readlink -f "$MODEL_TARGET" || true)"
  if [ -n "$RESOLVED_MODEL" ] && [ -f "$RESOLVED_MODEL" ]; then
    SIZE_BYTES="$(stat -c %s "$RESOLVED_MODEL" 2>/dev/null || echo 0)"
    if [ "$SIZE_BYTES" -lt 100000000 ]; then
      echo "[FAIL] Model file too small ($SIZE_BYTES B): $RESOLVED_MODEL" >&2
      exit 1
    fi
    rm -f "$MODEL_TARGET"
    mv "$RESOLVED_MODEL" "$MODEL_TARGET"
    echo "[PASS] Promoted model from symlink -> real file: $MODEL_TARGET ($SIZE_BYTES B)"
  else
    rm -f "$MODEL_TARGET"
  fi
fi

if [ ! -f "$MODEL_TARGET" ]; then
  for cand in \
    "/home/arduino/exo-stage8a/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf" \
    "/home/arduino/survive-x-exo/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf"; do
    if [ -f "$cand" ]; then
      mv "$cand" "$MODEL_TARGET"
      echo "[PASS] Moved model $cand -> $MODEL_TARGET"
      break
    fi
  done
fi

if [ ! -f "$MODEL_TARGET" ] || [ -L "$MODEL_TARGET" ]; then
  echo "[FAIL] Real non-symlink LFM2.5-1.2B-Instruct-Q4_K_M.gguf missing at $MODEL_TARGET" >&2
  exit 1
fi
MODEL_BYTES="$(stat -c %s "$MODEL_TARGET" 2>/dev/null || echo 0)"
if [ "$MODEL_BYTES" -lt 500000000 ]; then
  echo "[FAIL] Unexpected model size at $MODEL_TARGET: $MODEL_BYTES bytes" >&2
  exit 1
fi
echo "[PASS] Verified GGUF weight: $MODEL_TARGET ($MODEL_BYTES B)"

for cal in bench_compass_cal.json touch_cal_v612.json joy_cal.json; do
  DST="$APP_DIR/calibration/$cal"
  if [ ! -s "$DST" ]; then
    for cand in \
      "/home/arduino/exo-stage8a/retained/calibration/$cal" \
      "/etc/exo/calibration/$cal"; do
      if [ -s "$cand" ]; then
        cp -f "$cand" "$DST"
        echo "[PASS] Copied $cand -> $DST"
        break
      fi
    done
  fi
  if [ ! -s "$DST" ]; then
    echo "[FAIL] Missing required calibration file: $DST" >&2
    exit 1
  fi
done

if [ ! -x "$LLAMA_SERVER" ]; then
  echo "[FAIL] Preserved llama-server missing at $LLAMA_SERVER" >&2
  exit 1
fi
echo "[PASS] Verified llama-server, calibration files, and GGUF before cleanup."

chown -R arduino:arduino "$APP_DIR"
chmod 0640 "$APP_DIR"/calibration/*.json

# 2. Stop & disable all obsolete SURVIVE-X / EXO V1 services
echo ""
echo "[STEP 2/6] Stopping & removing legacy SURVIVE-X and EXO V1 systemd units..."
OLD_UNITS=(
  exo-handheld.service
  exo-backend.service
  exo-backend-unlock.path
  survivex.service
  survivex.service.before-lfm
)
systemctl stop exo-v2.service 2>/dev/null || true
for u in "${OLD_UNITS[@]}"; do
  systemctl stop "$u" 2>/dev/null || true
  systemctl disable "$u" 2>/dev/null || true
  if [ -f "/etc/systemd/system/$u" ] || [ -L "/etc/systemd/system/$u" ]; then
    rm -f "/etc/systemd/system/$u"
    echo "[CLEAN] Removed unit /etc/systemd/system/$u"
  fi
done
systemctl daemon-reload
systemctl reset-failed 2>/dev/null || true

# 3. Safely unmount /var/lib/exo if mounted & remove obsolete installations
echo ""
echo "[STEP 3/6] Unmounting any EXO V1 cipher mount and cleaning obsolete directories..."
if mountpoint -q /var/lib/exo 2>/dev/null || grep -q ' /var/lib/exo ' /proc/mounts 2>/dev/null; then
  fusermount -u /var/lib/exo 2>/dev/null || umount /var/lib/exo
  echo "[PASS] Unmounted /var/lib/exo"
fi
if mountpoint -q /var/lib/exo 2>/dev/null || grep -q ' /var/lib/exo ' /proc/mounts 2>/dev/null; then
  echo "[FAIL] /var/lib/exo is still mounted; aborting cleanup safely." >&2
  exit 1
fi

OBSOLETE_PATHS=(
  /home/arduino/survive-x-exo
  /opt/survive-x-exo
  /home/arduino/exo-stage8a
  /home/arduino/exo-storage
  /var/lib/exo
  /etc/exo
  /usr/local/sbin/exo-unlock
  /home/arduino/survive-x-exo-v2-backups
)
for p in "${OBSOLETE_PATHS[@]}"; do
  if [ -e "$p" ] || [ -L "$p" ]; then
    rm -rf "$p"
    echo "[CLEAN] Removed $p"
  fi
done

# 4. Run V2 .venv, imports, and unoq_app.py --check
echo ""
echo "[STEP 4/6] Verifying V2 runtime, imports, and Stage 02 MCU firmware compile..."
bash "$APP_DIR/deploy/unoq/deploy_v2_unoq.sh" --preflight-only

# 5. Upload updated Stage 02 MCU firmware & start sole exo-v2.service
echo ""
echo "[STEP 5/6] Flashing Stage 02 Lunar Amber MCU firmware & activating exo-v2.service..."
UPLOAD_PORT="${EXO_MCU_PORT:-}"
if [ -z "$UPLOAD_PORT" ]; then
  UPLOAD_PORT="$(run_as_arduino arduino-cli board list 2>/dev/null | awk '/unoq|STM32|Arduino/ {print $1; exit}' || true)"
fi
if [ -n "$UPLOAD_PORT" ]; then
  run_as_arduino arduino-cli upload -p "$UPLOAD_PORT" --fqbn arduino:zephyr:unoq --input-dir "$FW_BUILD_DIR" "$APP_DIR/unoq_sketch"
else
  run_as_arduino arduino-cli upload --fqbn arduino:zephyr:unoq --input-dir "$FW_BUILD_DIR" "$APP_DIR/unoq_sketch"
fi
sleep 2

install -m 0644 "$APP_DIR/deploy/unoq/exo-v2.service" /etc/systemd/system/exo-v2.service
systemctl daemon-reload
systemctl enable exo-v2.service
systemctl restart exo-v2.service
sleep 4

echo ""
echo "[STEP 6/6] Post-Cutover Verification & Reclaimed Storage Report..."
systemctl is-active arduino-router.service
systemctl is-active exo-v2.service
systemctl list-units --all 'exo*' 'survivex*' --no-pager || true

AFTER_USED_KB="$(df -Pk /home/arduino | awk 'NR==2 {print $3}')"
AFTER_AVAIL_KB="$(df -Pk /home/arduino | awk 'NR==2 {print $4}')"
RECLAIMED_KB=$((BEFORE_USED_KB - AFTER_USED_KB))
RECLAIMED_MB=$((RECLAIMED_KB / 1024))
echo "[STORAGE] Before Used=${BEFORE_USED_KB} KB, After Used=${AFTER_USED_KB} KB, Reclaimed=${RECLAIMED_KB} KB (~${RECLAIMED_MB} MiB)"
df -h / /home
echo "[REMAINING] /home/arduino:"
ls -la /home/arduino
echo "[REMAINING] /opt:"
ls -la /opt
echo "[JOURNAL] Recent exo-v2.service logs:"
journalctl -u exo-v2.service -n 25 --no-pager || true
echo "=================================================================="
echo "CLEAN CUTOVER + EXO V2 STAGE 02 DEPLOYMENT COMPLETE"
echo "=================================================================="
