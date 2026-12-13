# SURVIVE-X: EXO V2 — Build, Test & Deployment Guide

## 1. Workstation Build & Verification (macOS)

```bash
cd /Users/kavya/SURVIVE-X-EXO-V2
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install pillow pygame requests
```

Run the regression suite and offline JS tests:
```bash
.venv/bin/python -m unittest discover -s tests -t .
node tests/test_browser_compass.mjs
node tests/test_rescue.mjs
```

Launch the 320×240 desktop simulator:
```bash
.venv/bin/python app.py --handheld --simulate
```

---

## 2. Arduino UNO Q Deployment (`/home/arduino/survive-x-exo-v2`)

### Design Guarantees
- **Isolated V2 directory:** `/home/arduino/survive-x-exo-v2` (on the 18 GiB `/home/arduino` partition; leaves `/home/arduino/survive-x-exo` and `/home/arduino/exo-storage` untouched).
- **Zero broken venvs:** Creates a native ARM64 `.venv` directly on the UNO Q and verifies Python module imports + `unoq_app.py --check` as user `arduino`.
- **Reuses device assets:** Links existing `/home/arduino/exo-stage8a/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf` and preserves retained board calibrations (`bench_compass_cal.json`, `touch_cal_v612.json`, `joy_cal.json`).
- **No encrypted volume dependency:** Runs standalone without `gocryptfs` or `/var/lib/exo`.
- **Conflict-safe:** Detects and stops `exo-handheld.service`, `exo-backend.service`, `exo-backend-unlock.path`, and `survivex.service` while saving their prior activation state for instant rollback.

### Stage Bundle & Run Preflight over ADB
```bash
cd /Users/kavya/SURVIVE-X-EXO-V2
chmod +x deploy/unoq/*.sh
./deploy/unoq/stage_v2_adb.sh 1489185379
```

### Apply Firmware + Systemd Service (Single Consolidated Privileged Command)
```bash
adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2/deploy/unoq/deploy_v2_unoq.sh'
```

### Rollback
```bash
adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2/deploy/unoq/rollback_v2_unoq.sh'
```
