# SURVIVE-X: EXO V2 — Stage 01 Foundation Report

**Date:** 2026-12-05  
**Workspace:** `/Users/kavya/SURVIVE-X-EXO-V2`  
**Target Device:** Arduino UNO Q (`1489185379`, Qualcomm QRB2210 ARM64 + STM32U585 MCU)  

---

## 1. Exact Original Foundation Revision

- **Authoritative Source:** `/Users/kavya/SURVIVE-X-QWEN-OPT` (strictly read-only, clean working tree)
- **Git Revision:** `bfd5c738b36f9e206233f38699cd121478ed8222`
- **Branch / Tag:** `feature/stage6.2-ui-overhaul` / `tag: v6.6.5.1`
- **Verified Scope of `bfd5c73`:** Includes Stage 6.2 Neon Horizon UI (`3e44471` / `39e84a4`), Stage 6.3.1 MCU boot screen & phantom input fix (`adc8475` / `f1c52df`), Stage 6.6.1 streamed llama completion validation (`1b2f1c0`), Stage 6.6.2 XPT2046 touch accuracy (`e98e50c`), Stage 6.6.3 batched row TFT transfers & dirty region compositing (`949598e`), Stage 6.6.3.1 peripheral ADC health gate (`598d834`), Stage 6.6.4.1 8-sector ellipse compass calibration & MCU lease sync (`d944402`), and Stage 6.6.5.1 LFM2.5-1.2B turbo inference tuning (`bfd5c73`).

---

## 2. Source Components Copied and Why

All core runtime, hardware, rendering, calibration, diagnostic, firmware, and test files from `bfd5c73` were copied into `/Users/kavya/SURVIVE-X-EXO-V2`:

- **Handheld UI & Renderer:** `app.py`, `handheld.py`, `theme.py`, `neon_wallpaper.py`, `buzzer.py`, `wokwi/display_adapter.py` — preserves the proven 320×240 framebuffer, Profile 3 incremental encoder, QWERTY/symbols keyboard, Quick Settings, and audio feedback.
- **UNO Q Bridge & Runtime:** `unoq_app.py`, `unoq_bridge.py`, `runtime_profiler.py` — preserves the non-blocking `sx_part` / `sx_event` Router Bridge RPC transport and headless service entry point.
- **MCU Firmware & Diagnostics:** `unoq_sketch/` (`unoq_sketch.ino`, `dial_motion.h`, `neon_wallpaper.h`, `tft_transfer.h`), `diag_tft_sketch/`, `diag_compass_60s.py`, `diag_graphical_frame.py` — proven STM32U585 Zephyr firmware (`ILI9341` HW SPI `D10/D9/D8/D11/D13`, `XPT2046` Soft SPI `D6/D7/A2/A3`, `QMC5883P` I2C `0x2C` `D18/D19`, Joystick `A0/A1/D4`, Encoder `D2/D3/D5`).
- **Calibration & Sensors:** `touch_calibration.py`, `joystick_calibration.py`, `compass_calibration.py`, `bench_compass_cal.json`, `hardware_sensors.py`, `sensor_sources.py`, `wireless_gnss.py`, `phone_bridge.py`, `navigation.py`, `ghost_mode.py`, `ghost_runtime.py`.
- **AI, Persistence & Gazetteer:** `ai_worker.py`, `chat.py`, `benchmark_lfm_unoq.py`, `journey.py`, `device_session.py`, `places.py`, `global_places.py`, `places.db`, `places_bengaluru.db`.
- **Tests, Tools & Docs:** `tests/`, `tools/`, `docs/` (excluding `docs/screenshots/`), `deploy/unoq/`.
- **Excluded:** `.git/`, `.venv/`, `__pycache__/`, `*.pyc`, `.DS_Store`, `.survivex-sound`, `.world-build-final/`, `backups/`, `places_world.db`, `places_world.db.gz`, `geonames-sources/`, `android-phone/`, `presentation/`, `wokwi/build/`, and local user `waypoints.json` (replaced with clean fictional Mount Rainier simulated waypoints so `test_navigation_safety.py` runs cleanly).

---

## 3. Previous EXO Datasets and Logic Available for Migration

Full details are recorded in [SOURCE_INVENTORY.md](file:///Users/kavya/SURVIVE-X-EXO-V2/SOURCE_INVENTORY.md). Key reusable assets audited in `/Users/kavya/SURVIVE-X-EXO` (read-only):

- **Lunar Gazetteer:** `data/lunar/processed/lunar_exo.sqlite` (`5.2 MiB`, `9,087` IAU features, `28` landing sites, `Moon_2000` CRS) + `data/lunar/raw/lroc_color_poles_1k.jpg` (`136 KiB`) & `frontend/public/maps/lroc_*.jpg`.
- **Space Knowledge Corpus:** `data/knowledge/space_corpus/space_knowledge.sqlite` (`3.0 MiB`, `13` documents, `1,673` passages) + `data/knowledge/nasa/` (`passages.sqlite` `536 KiB` + 7 JSON sources).
- **LFM Model Config:** `data/models/registry.json` (`LFM2.5-1.2B-Instruct-Q4_K_M`, SHA-256 `b1b3de11...`); weights already exist on UNO Q.
- **Mission `LUNA-01`:** `data/missions/luna-01.json` (`20 KiB`, `exo-mission-v2`, 5 phases / 23 tasks), `luna-01-docs.json`, `data/knowledge/docs/*.md`.
- **Tested Business Logic:** `backend/navigation/{geodesy,gazetteer,positioning,service}.py`, `backend/resources/engine.py`, `backend/communications/engine.py`, `backend/blackbox/__init__.py`, `backend/mission/{schema,guard,versions,documents,__init__}.py`, `backend/intelligence/{retrieval,space_evidence,mission_answers}.py`.
- **Explicitly Excluded:** `backend/security/` (multi-user RBAC & vault), `commission_unoq_gocryptfs.sh`, `unlock_unoq.sh`, and operational `.ascend-private/` / `exo_stage1.sqlite`.

---

## 4. Files and Configuration Created/Changed in V2

- [PROJECT_SPEC.md](file:///Users/kavya/SURVIVE-X-EXO-V2/PROJECT_SPEC.md) — Approved product specification.
- [PROJECT_RULES.md](file:///Users/kavya/SURVIVE-X-EXO-V2/PROJECT_RULES.md) — Engineering constraints and read-only source policy.
- [SOURCE_INVENTORY.md](file:///Users/kavya/SURVIVE-X-EXO-V2/SOURCE_INVENTORY.md) — Source & EXO reuse inventory.
- [IMPLEMENTATION_PLAN.md](file:///Users/kavya/SURVIVE-X-EXO-V2/IMPLEMENTATION_PLAN.md) — Six-stage implementation roadmap.
- [BUILD_AND_DEPLOYMENT.md](file:///Users/kavya/SURVIVE-X-EXO-V2/docs/BUILD_AND_DEPLOYMENT.md) — Build, test, and UNO Q deployment instructions.
- [exo-v2.service](file:///Users/kavya/SURVIVE-X-EXO-V2/deploy/unoq/exo-v2.service) — Standalone systemd unit (`User=arduino`, `WorkingDirectory=/home/arduino/survive-x-exo-v2`, `SupplementaryGroups=arduino-router`, no `/var/lib/exo` mount dependency).
- [deploy_v2_unoq.sh](file:///Users/kavya/SURVIVE-X-EXO-V2/deploy/unoq/deploy_v2_unoq.sh) — Consolidated UNO Q deployment entry point (preflight, conflict detection, calibration preservation, model symlink, native `.venv` creation & import verification as `arduino`, `arduino-cli` compile/upload, backup/rollback trap, systemd activation).
- [stage_v2_adb.sh](file:///Users/kavya/SURVIVE-X-EXO-V2/deploy/unoq/stage_v2_adb.sh) — Clean ADB staging tarball script (excludes `.git`, `.venv`, `__pycache__`, `*.gguf`, large DBs).
- [rollback_v2_unoq.sh](file:///Users/kavya/SURVIVE-X-EXO-V2/deploy/unoq/rollback_v2_unoq.sh) — Stops/disables `exo-v2.service` and restores prior service activation state from backup.
- [waypoints.json](file:///Users/kavya/SURVIVE-X-EXO-V2/waypoints.json), [requirements.txt](file:///Users/kavya/SURVIVE-X-EXO-V2/requirements.txt), [.gitignore](file:///Users/kavya/SURVIVE-X-EXO-V2/.gitignore).

---

## 5. Actual UNO Q Findings (Read-Only Diagnostics on `1489185379`)

Collected over ADB before USB connection dropped:
- **OS & Kernel:** Debian GNU/Linux 13 (trixie) `aarch64`, Linux `7.0.0-g122c2c22d838`.
- **Storage Health:**
  - `/` (`/dev/mmcblk0p68`): `9.8G` total, `7.8G` used, `1.5G` available (`85%`).
  - `/home/arduino` (`/dev/mmcblk0p69`): `18G` total, `2.9G` used, `15G` available (`17%`) — confirms `/home/arduino/survive-x-exo-v2` is the correct deployment path.
- **Memory Baseline:** `3.6Gi` total, `555Mi` used, `2.4Gi` free, `3.0Gi` available, `1.8Gi` swap (`0B` used).
- **Conflicting & Existing Services:**
  - `exo-handheld.service`: `enabled`, **currently `active (running)`** (PID `651`, user `exo`, running `/opt/survive-x-exo/.venv/bin/python -m backend.embedded.unoq` -> owns `/var/run/arduino-router.sock` and the TFT display). Observed journal error in old EXO: `AttributeError: 'list' object has no attribute 'split'` at `unoq.py:84` + `Bridge link resetting (TimeoutError)`.
  - `exo-backend.service`: `enabled`, `inactive (dead)` — skipped because `ConditionPathIsMountPoint=/var/lib/exo` (`gocryptfs` cipher at `/home/arduino/exo-storage/cipher`) is unmounted.
  - `exo-backend-unlock.path`: `enabled`.
  - `survivex.service`: `disabled` (legacy `/home/arduino/SURVIVE-X` unit).
  - `arduino-router.service`: `active (running)` (`/var/run/arduino-router.sock` `srw-rw---- root:arduino-router`, `/dev/ttyHS1`).
- **Existing Hardware / Toolchain / AI Assets:**
  - `arduino-cli` present (`/usr/bin/arduino-cli`), libraries at `/home/arduino/Arduino/libraries`, `python3` `3.13.5`, user `arduino` belongs to `arduino-router`, `dialout`, `sudo`, `video`, `input`, `gpiod`.
  - `llama-server` verified at `/home/arduino/llama.cpp/build/bin/llama-server` (`72,576` B) with shared libraries in `/home/arduino/llama.cpp/`.
  - `LFM2.5-1.2B-Instruct-Q4_K_M.gguf` verified at `/home/arduino/exo-stage8a/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf` (symlinked from `/home/arduino/survive-x-exo/data/models/`).
  - Retained calibrations verified at `/home/arduino/exo-stage8a/retained/calibration/`: `bench_compass_cal.json` (`QMC5883P`, `cal_status: VERIFIED`, `mounting_offset_deg: 137.34`, `329` inliers), `touch_cal_v612.json` (`5-point affine`, `rmse: 5.938`), `joy_cal.json` (`deadzone: 450`, `trigger: 950`).
  - Retained original firmware at `/home/arduino/exo-stage8a/retained/firmware/unoq_sketch/` matched `/Users/kavya/SURVIVE-X-QWEN-OPT/unoq_sketch/` **SHA-256 byte-for-byte** (`f8a24256...` for `unoq_sketch.ino`). Active `/home/arduino/exo-stage8a/firmware/unoq_sketch/unoq_sketch.ino` (`359d9905...`) had EXO `sx_b` additions.
- **Privilege & Connectivity Boundary:** `sudo -n true` returned `sudo: a password is required`. Mid-inspection, ADB device `1489185379` dropped off USB (`adb devices` empty; `10.172.110.68` unreachable), blocking live staging and deployment until USB-C connection and sudo authentication are provided.

---

## 6. Deployment and Rollback Commands

Once the UNO Q (`1489185379`) is reconnected via USB-C:

1. **Stage bundle and run non-privileged preflight + native `.venv` + firmware compile:**
   ```bash
   cd /Users/kavya/SURVIVE-X-EXO-V2
   ./deploy/unoq/stage_v2_adb.sh 1489185379
   ```
2. **Apply firmware upload, stop conflicting services, install and start `exo-v2.service` (single consolidated sudo command):**
   ```bash
   adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2/deploy/unoq/deploy_v2_unoq.sh'
   ```
3. **Rollback to prior service state if needed:**
   ```bash
   adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2/deploy/unoq/rollback_v2_unoq.sh'
   ```

---

## 7. Automated Test & Build Results (Mac)

| Check | Result | Details |
|---|---|---|
| Python unit/integration suite (`.venv/bin/python -m unittest discover -s tests -t .`) | **PASS** | `296` tests run in `16.101s` (`OK`, `3` skipped: 2 requiring excluded 2.8 GB `places_world.db`, 1 requiring live OSM extraction fixture) |
| Node.js offline browser & Black Box tests (`node tests/test_browser_compass.mjs`, `node tests/test_rescue.mjs`) | **PASS** | Both exited `0` with `PASS` |
| Asset integrity check (`.venv/bin/python deploy/unoq/check_assets.py`) | **PASS** | All `23` core scripts and `2` SQLite DBs (`places.db`, `places_bengaluru.db`) passed SHA-256 & `PRAGMA integrity_check` (GGUF expected on target) |
| Render benchmark (`tools/benchmarks/render_stage663.py`) | **PASS** | `missed_keyboard_actions=0`, `p95_host_action_ms=0.041`, `peak_rss_native=49,004,544` bytes (`46.7 MiB`) |
| Shell syntax lint (`bash -n deploy/unoq/*_v2_*.sh`) | **PASS** | Zero syntax errors |
| MCU Firmware Compile (`unoq_sketch` for `arduino:zephyr:unoq`) | **PASS** | `346,892` B flash (`44%`), `97,028` B global RAM (`37%`) |
| MCU Diag TFT Compile (`diag_tft_sketch` for `arduino:zephyr:unoq`) | **PASS** | `96,076` B flash (`12%`), `39,804` B global RAM (`15%`) |

---

## 8. Hardware Telemetry Results & Acceptance Criteria Status

| Criterion | Status | Evidence / Notes |
|---|---|---|
| Source repositories unmodified | **PASS** | Verified `git status --short` clean on `SURVIVE-X-QWEN-OPT`; zero writes to `SURVIVE-X-EXO` |
| V2 builds successfully | **PASS** | Mac `.venv`, 296 Python tests, 2 JS tests, `unoq_sketch` + `diag_tft_sketch` compiled |
| V2 starts through UNO Q runtime (`exo-v2.service`) | **PENDING** | Blocked by ADB USB disconnect + interactive `sudo` boundary |
| MCU Bridge responds (`arduino-router` + `unoq_sketch`) | **PENDING** | `arduino-router.service` observed active; V2 Bridge handshake pending deployment |
| Display renders valid content (320×240 ILI9341) | **PENDING** | Requires V2 deployment + physical visual confirmation |
| Touch inputs map correctly (XPT2046 + 5-pt affine) | **PENDING** | Board `touch_cal_v612.json` (`rmse=5.938`) located & preserved; physical tap check pending |
| Joystick & encoder produce expected events | **PENDING** | Board `joy_cal.json` located & preserved; physical actuation check pending |
| Calibration persists across restarts | **PENDING** | Pending deployment & `systemctl restart exo-v2.service` |
| Service restarts without white screen / broken transport | **PENDING** | Pending deployment |
| No conflicting apps control display simultaneously | **PENDING** | `exo-handheld.service` detected as active conflict; automated stop included in `deploy_v2_unoq.sh` |
| Existing AI executable & model remain accessible | **PASS (Telemetry) / PENDING (V2 `--check`)** | `/home/arduino/llama.cpp/build/bin/llama-server` and `LFM2.5-1.2B-Instruct-Q4_K_M.gguf` verified on board via ADB read-only check |
| Memory & storage usage recorded | **PASS** | Board baseline `555Mi/3.6Gi` RAM, `/home/arduino` `15G` free (`17%` used); Mac V2 repo `5.4 MiB` (excluding `.venv` & `build`) |
| Rollback mechanism available | **PASS (Staged)** | `rollback_v2_unoq.sh` created & syntax-checked; live test pending deployment |

---

## 9. Physical Checks Verified vs Pending

- **Verified via Telemetry:** OS, storage partitions, memory baseline, active `arduino-router.service`, conflicting `exo-handheld.service`, `llama-server` binary, GGUF weight presence, retained board calibrations (`bench_compass_cal.json`, `touch_cal_v612.json`, `joy_cal.json`), and Mac `unoq_sketch` compilation.
- **Pending Physical Checks (Operator / On-Device):**
  1. Reconnect UNO Q (`1489185379`) over USB-C and execute the two deployment commands in Section 6.
  2. Visual check of boot screen, Lunar/SURVIVE-X home screen, and absence of white screen across `systemctl restart exo-v2.service`.
  3. Touch tap mapping across corners and keyboard using `touch_cal_v612.json`.
  4. Physical joystick (`A0/A1/D4`), rotary encoder (`D2/D3/D5`), and QMC5883P compass heading response (`unoq_app.py --compass-diag`).

---

## 10. Storage and Memory Measurements

- **V2 Source Footprint (Mac, excluding `.venv` & `build/`):** `~5.4 MiB` (`199` foundation files + V2 docs/scripts).
- **UNO Q `/home/arduino` Partition:** `18G` total, `2.9G` used, `15G` available (`17%`).
- **UNO Q `/` Partition:** `9.8G` total, `7.8G` used, `1.5G` available (`85%`).
- **UNO Q Baseline RAM:** `3.6Gi` total, `555Mi` used, `3.0Gi` available, `0B` swap used.
- **Mac Native Renderer Peak RSS (`render_stage663.py`):** `46.7 MiB` (`49,004,544` B).

---

## 11. Remaining Blockers

1. **USB ADB Connectivity Lost (`1489185379`):** Device disconnected mid-session after initial diagnostics; `adb devices` currently lists zero devices and `10.172.110.68` is unreachable.
2. **Privileged `sudo` Authentication Required on UNO Q:** `sudo -n true` fails (`a password is required`), so stopping `exo-handheld.service`, flashing `unoq_sketch`, and installing/starting `/etc/systemd/system/exo-v2.service` require interactive operator execution of the single consolidated `sudo` command.

---

## 12. Readiness for Stage 02

- **Mac Workstation Foundation:** **READY** — Clean V2 Git repo, full documentation, 296/296 runnable Python tests passing, JS tests passing, firmware compiling cleanly, consolidated deployment & rollback scripts ready.
- **Physical UNO Q Runtime Cutover:** **PENDING** — Ready for immediate staging & one-command privileged activation as soon as the UNO Q USB-C ADB connection (`1489185379`) is restored and the operator runs the consolidated `sudo` deploy command. Stage 02 UI work should wait until Stage 01 physical display/touch/joystick/encoder cutover on the UNO Q is verified.
