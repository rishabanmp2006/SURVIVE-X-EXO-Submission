# STAGE 02 — LUNAR INTERFACE & CLEAN CUTOVER REPORT

**Product:** `SURVIVE-X: EXO` (V2 Clean Rebuild)  
**Team:** `SyMbioTe` — *INTELLIGENCE. BEYOND EARTH.*  
**Target Hardware:** Arduino UNO Q (`QRB2210` ARM64 + `STM32U585` MCU, `ILI9341` 320×240 SPI TFT, `XPT2046` touch, analog joystick, rotary encoder, `QMC5883P` compass, ADB serial `1489185379`)  
**Scope:** Part A (Clean UNO Q Cutover Plan & Consolidation) + Part B (Stage 02 Lunar Interface)

---

## 1. Executive Summary

- **Stage 02 Lunar Interface (Part B) is implemented, staged onto UNO Q (`1489185379`), and verified across Mac tests, visual 320×240 renders, and on-device compilation/asset checks.**
- **Staged runtime on UNO Q:** All updated V2 Python modules, lunar wallpaper (`neon_wallpaper.py`), MCU sketch + RGB565 wallpaper (`unoq_sketch/`), calibration JSONs (`bench_compass_cal.json`, `touch_cal_v612.json`, `joy_cal.json`), and consolidated cutover script (`deploy/unoq/clean_and_deploy_v2.sh`) are staged under `/home/arduino/survive-x-exo-v2`.
- **Single-command privileged cutover pending user sudo:** Because `sudo -n true` on UNO Q (`1489185379`) requires an interactive password, stopping/removing legacy root-owned services & folders (Part A), moving `LFM2.5-1.2B-Instruct-Q4_K_M.gguf` out of `/home/arduino/exo-stage8a`, flashing the updated Stage 02 `unoq_sketch` firmware onto `STM32U585`, and restarting `exo-v2.service` as sole display owner await **one consolidated command**:

```bash
adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2/deploy/unoq/clean_and_deploy_v2.sh'
```

---

## 2. Implemented Stage 02 Deliverables

1. **Lunar Amber Design System & Earthrise Wallpaper**
   - [tools/generate_neon_wallpaper.py](file:///Users/kavya/SURVIVE-X-EXO-V2/tools/generate_neon_wallpaper.py): Procedural deep-space (`#08090D`), starfield, Earthrise planet with atmospheric glow, and amber-rimmed lunar ridges/craters generating `neon_wallpaper.py` (`43,285` base85 chars) and `unoq_sketch/neon_wallpaper.h` (`153,600` bytes RGB565).
   - [theme.py](file:///Users/kavya/SURVIVE-X-EXO-V2/theme.py) & [app.py](file:///Users/kavya/SURVIVE-X-EXO-V2/app.py): Approved Lunar Amber palette (`#08090D`, `#25211C`, `#FFB547`, `#FFD88A`, `#F5F2EA`, `#A69C8C`, `#42D392`, `#F58B36`, `#FF4545`) and bespoke vector icons (`mission_ai`, `ai`, `nav`, `resources`, `echo`, `system`, `lock`, `settings`).

2. **Animated Boot Splash & MCU Boot Screen**
   - [unoq_sketch/unoq_sketch.ino](file:///Users/kavya/SURVIVE-X-EXO-V2/unoq_sketch/unoq_sketch.ino): Lunar Amber MCU boot emblem, `SURVIVE-X: EXO`, `INTELLIGENCE. BEYOND EARTH.`, `TEAM SYMBIOTE`, and `#FFB547` / `0xFDA8` touch feedback.
   - [handheld.py](file:///Users/kavya/SURVIVE-X-EXO-V2/handheld.py) & [unoq_app.py](file:///Users/kavya/SURVIVE-X-EXO-V2/unoq_app.py): Animated `Screen.STARTUP` progress bar over Earthrise wallpaper (`boot_sequence=True` by default on UNO Q).

3. **Single 4-Digit PIN Authentication**
   - [exo_auth.py](file:///Users/kavya/SURVIVE-X-EXO-V2/exo_auth.py): Salted `PBKDF2-HMAC-SHA256` 4-digit PIN storage (`default "1234"`), progressive attempt throttling (`10s` / `30s` / `60s`), atomic persistence, cold-boot and manual-lock-only enforcement, plus PIN change, enable/disable, and `Lock Now` in `System -> PIN/Lock` (`page == 6`).

4. **Animated 6-App Horizontal Carousel & Screen Flows**
   - [handheld.py](file:///Users/kavya/SURVIVE-X-EXO-V2/handheld.py): Horizontal sliding carousel (`shift_carousel`, touch swipe, adjacent card taps, joystick `LEFT/RIGHT`, rotary encoder `UP/DOWN`, `SELECT`) exposing all six approved entry points:
     1. `Mission AI` (`Screen.MISSION_AI`, honest `STG3` Stage 03 placeholder — no fabricated checklists/outputs)
     2. `Knowledge AI` (`Screen.ASSISTANT_INFO`, Lunar Amber chat bubbles + full-screen QWERTY/symbols keyboard)
     3. `Navigation` (`Screen.NAVIGATION`, clearly distinguishing Earth GNSS / `QMC5883P` from upcoming Stage 04 Lunar Map)
     4. `Resource Guard` (`Screen.RESOURCE_GUARD`, honest `STG4` Stage 04 placeholder — no fabricated telemetry)
     5. `Echo Link` (`Screen.ECHO_LINK`, honest `STG4` Stage 04 placeholder)
     6. `System` (`Screen.STATUS`, Compass dial & wizard, Joystick calibration, Black Box log, `PIN/Lock`, `Coords`, `Details`, `About`)
   - **Quick Settings Overlay (`Setup`):** Audio feedback toggle, Analog Joystick toggle, Rotary Encoder toggle, exclusive access to `Contingency Mode` (`Screen.CONTINGENCY`), `Lock`, and `Shutdown`.

---

## 3. UNO Q Pre-Cutover Audit & Consolidated Clean Cutover Script

Inspected on ADB device `1489185379` prior to cutover:

- **Mounts:** `/var/lib/exo` is **not mounted** (`fuse.gocryptfs` inactive).
- **Systemd state:** `exo-v2.service` is `active (running)`; `exo-backend-unlock.path` is `failed`; `exo-backend.service` and `exo-handheld.service` are `inactive (dead)`; unit files `/etc/systemd/system/{exo-handheld.service,exo-backend.service,exo-backend-unlock.path,survivex.service,survivex.service.before-lfm}` remain on disk.
- **Preserved board assets verified:**
  - `/home/arduino/survive-x-exo-v2/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf` is currently a symlink to `/home/arduino/exo-stage8a/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf` (`GGUF` valid).
  - `/home/arduino/survive-x-exo-v2/calibration/{bench_compass_cal.json,joy_cal.json,touch_cal_v612.json}` exist as regular files (`842 B`, `300 B`, `613 B`).
  - `/home/arduino/llama.cpp/build/bin/llama-server`, `/home/arduino/Arduino/libraries`, `arduino-router.service`, and `arduino-cli` are intact.
- **Storage audit baseline (`/dev/mmcblk0p68`, `9.8G` total):**
  - Pre-cutover filesystem: `7.8G` used, `1.5G` available (`85%`).
  - Obsolete directories targeted for removal by [deploy/unoq/clean_and_deploy_v2.sh](file:///Users/kavya/SURVIVE-X-EXO-V2/deploy/unoq/clean_and_deploy_v2.sh) (~`905M`+ gross, leaving the `~698M` GGUF once promoted into V2 -> net ~`207M`+ reclaimed, plus `exo-storage` / logs):
    - `/home/arduino/exo-stage8a` (`788M`, after moving `LFM2.5-1.2B-Instruct-Q4_K_M.gguf` into `/home/arduino/survive-x-exo-v2/models/`)
    - `/home/arduino/survive-x-exo` (`117M`, root-owned)
    - `/opt/survive-x-exo` (`0`, symlink to `/home/arduino/survive-x-exo`)
    - `/home/arduino/exo-storage` (`drwx------ exo:exo`, ciphertext store)
    - `/var/lib/exo`, `/etc/exo`, `/usr/local/sbin/exo-unlock`, `/home/arduino/survive-x-exo-v2-backups` (`32K`)
  - Actual post-cutover reclaimed `MiB` and `df -h` output will be printed by `clean_and_deploy_v2.sh` Step 6 upon execution.

---

## 4. Observed Verification Results

| Check | Environment | Result (Exact Observed Output) |
| :--- | :--- | :--- |
| Full Python suite (`.venv/bin/python -m unittest discover -s tests -t . -v`) | Mac (post-final edit) | **PASS:** Ran `301` tests in `18.426s` (`298` ok, `3` skipped: `test_installed_snapshot_offline_concurrent_readers`, `test_real_snapshot_aliases_and_regional_poi_boundary` in `tests.test_stage112`; `test_trek` in `tests.test_stage13` — optional GeoNames `places_world.db` snapshot not installed) |
| Browser JS suites (`node tests/test_browser_compass.mjs && node tests/test_rescue.mjs`) | Mac (post-final edit) | **PASS:** exit `0` |
| Asset integrity (`deploy/unoq/check_assets.py`) | Mac & UNO Q (`1489185379`) | **PASS:** All SQLite DBs & scripts verified; on UNO Q, `[PASS] Model: LFM2.5-1.2B-Instruct-Q4_K_M.gguf (GGUF magic valid=True)` |
| Render benchmark (`tools/benchmarks/render_stage663.py`) | Mac (post-final edit) | **PASS:** `home_full` p95 `11.453 ms` (`51.0` RPC / `3438.0` B), `home_idle` `9.246 ms` (`0.0` RPC), `transition` `0.349 ms`, `compass_view` `0.196 ms`, `keyboard_full` `0.322 ms`, `typing` `0.345 ms`, `missed_keyboard_actions=0`, `peak_rss_native=49266688` B |
| MCU Firmware Compile (`arduino-cli compile --fqbn arduino:zephyr:unoq`) | Mac & UNO Q (`1489185379`) | **PASS:** Flash `347048 / 786432` bytes (`44%`), RAM `97072 / 262144` bytes (`37%`), `165072` bytes free for local variables |
| ADB Staging + Preflight (`./deploy/unoq/stage_v2_adb.sh 1489185379`) | UNO Q (`1489185379`) | **PASS:** `1,917,937` bytes pushed, Python `3.13.5` `.venv` imports verified (`exo_auth`, `arduino.router_bridge`, `PIL`, `handheld`, `theme`, `neon_wallpaper`), `unoq_app.py --check` passed |
| Visually inspected UI renders (`docs/screenshots/stage02/00..11*.png`) | Mac (offscreen `320×240`) | **PASS:** Splash, Earthrise wallpaper, PIN lock, 6-app carousel, Quick Settings, Contingency, Knowledge AI, QWERTY keyboard, Navigation, System, PIN Settings |
| Clean cutover + MCU upload + `exo-v2.service` restart (`clean_and_deploy_v2.sh`) | UNO Q (`1489185379`) | **PENDING:** Blocked only on interactive `sudo` password |

---

## 5. Source Repository Isolation Check

- `/Users/kavya/SURVIVE-X-QWEN-OPT`: Untouched (read-only).
- `/Users/kavya/SURVIVE-X-EXO`: Untouched (read-only).

---

## 6. Operator Action Required to Complete Physical Cutover

Run the following single consolidated command from Mac, enter the `arduino` sudo password once when prompted, and verify the 320×240 SPI touchscreen boots directly into the **SURVIVE-X: EXO** Lunar Amber splash -> 4-digit PIN lock (`1234`) -> 6-app horizontal carousel:

```bash
adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2/deploy/unoq/clean_and_deploy_v2.sh'
```
