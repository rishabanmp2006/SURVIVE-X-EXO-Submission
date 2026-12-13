# SURVIVE-X: EXO V2 — Source & Asset Inventory

## 1. Authoritative Hardware & UI Foundation (`/Users/kavya/SURVIVE-X-QWEN-OPT`)
- **Pinned Git Revision:** `bfd5c738b36f9e206233f38699cd121478ed8222` (branch `feature/stage6.2-ui-overhaul`, tag `v6.6.5.1`)
- **Working Tree Status at Audit:** Clean (`git status --short` empty).

### Copied Foundation Components
| File / Directory | Purpose in V2 | Notes |
|---|---|---|
| `app.py`, `handheld.py`, `theme.py`, `neon_wallpaper.py`, `buzzer.py` | Core handheld UI state machine, 320×240 renderer, QWERTY keyboard, Quick Settings, wallpaper cache, audio | Preserved verbatim in Stage 01; Lunar Amber restyle & 6-app carousel in Stage 02 |
| `unoq_app.py`, `unoq_bridge.py`, `wokwi/display_adapter.py` | Headless UNO Q entry point, Profile 3 incremental renderer & `sx_part`/`sx_event` Router Bridge RPC | Preserved verbatim in Stage 01 |
| `unoq_sketch/` (`unoq_sketch.ino`, `dial_motion.h`, `neon_wallpaper.h`, `tft_transfer.h`) | STM32U585 Zephyr firmware: ILI9341 HW SPI (`D10/D9/D8/D11/D13`), XPT2046 Soft SPI (`D6/D7/A2/A3`), QMC5883P I2C (`0x2C`, `D18/D19`), Joystick (`A0/A1/D4`), Encoder (`D2/D3/D5`) | Verified byte-for-byte match against UNO Q `/home/arduino/exo-stage8a/retained/firmware/unoq_sketch/` |
| `diag_tft_sketch/`, `diag_compass_60s.py`, `diag_graphical_frame.py` | Standalone TFT, 60s compass, and graphical frame RPC diagnostics | Copied for Stage 01 verification |
| `touch_calibration.py`, `joystick_calibration.py`, `compass_calibration.py` | 5-point affine touch calibration, joystick ADC health gate, 8-sector ellipse compass calibration | Preserved; board-verified calibrations retained on UNO Q |
| `navigation.py`, `hardware_sensors.py`, `sensor_sources.py`, `wireless_gnss.py`, `phone_bridge.py`, `ghost_mode.py`, `ghost_runtime.py` | Terrestrial GNSS/NMEA, QMC5883P fusion, PDR dead reckoning, phone bridge | Earth hardware sensors reused directly; lunar navigation added in Stage 04 |
| `ai_worker.py`, `chat.py`, `benchmark_lfm_unoq.py` | Bounded `llama-server` worker (`LFM2.5-1.2B-Instruct-Q4_K_M`) with streaming & cancellation | Stage 6.6.5.1 turbo tuning reused in Stage 03 |
| `journey.py`, `device_session.py`, `places.py`, `global_places.py`, `places.db`, `places_bengaluru.db` | Cryptographic journey ledger & offline SQLite gazetteers | Reused; `places_world.db*` (4.0 GB) excluded from V2 repo |
| `deploy/unoq/*`, `tests/*`, `tools/*`, `docs/*` | Original deployment scripts, test suite, benchmarks, engineering reports | Excluded `.git`, `.venv`, `__pycache__`, `backups/`, `geonames-sources/`, `android-phone/`, `presentation/`, `docs/screenshots/`, `wokwi/build/`, local `waypoints.json` |

---

## 2. Reusable EXO Assets & Logic (`/Users/kavya/SURVIVE-X-EXO`)
*Audited read-only during Stage 01; selective migration scheduled for Stages 03–05. Excluded: `backend/security/` (multi-user vault/accounts), `commission_unoq_gocryptfs.sh`, `unlock_unoq.sh`.*

| Asset / Module | Source Location | Format & Size | Dependencies | Migration Target & Risks |
|---|---|---|---|---|
| **Lunar Geographic DB** | `data/lunar/processed/lunar_exo.sqlite` | SQLite (`5.2 MiB`, `9,087` IAU features, `28` landing sites, `Moon_2000` CRS) | `sqlite3` (stdlib) | **Stage 04.** Low risk; read-only `?mode=ro`, `ingestion_report.json` verifies SHA-256. |
| **NASA LROC Map Imagery** | `data/lunar/raw/lroc_color_poles_1k.jpg`, `frontend/public/maps/lroc_*.jpg` | JPEG / GeoTIFF (`136 KiB` 1k JPEG; `2k` pole/global JPEGs) | `Pillow` (pre-render for 320×240) | **Stage 04/05.** Resize/cache for 320×240 TFT; avoid loading 3.2 MiB TIFF at runtime. |
| **Space Knowledge Corpus** | `data/knowledge/space_corpus/space_knowledge.sqlite` + `nasa/*.json` | SQLite (`3.0 MiB`, `13` docs, `1,673` passages) + `passages.sqlite` (`536 KiB`) | `sqlite3` (stdlib) | **Stage 03.** Self-contained FTS/passage corpus; verify citations/chunk schema before wiring. |
| **LFM2.5 Model Config** | `data/models/registry.json`, `LFM2.5-1.2B-Instruct-Q4_K_M.gguf` (`697 MiB` on board) | JSON + GGUF (`b1b3de11...`) | `llama-server` (`/home/arduino/llama.cpp/build/bin/llama-server`) | **Stage 03.** Reuse single GGUF already on UNO Q (`/home/arduino/exo-stage8a/data/models/`). Do not copy duplicate GGUFs. |
| **Mission `LUNA-01` & Docs** | `data/missions/luna-01.json` (`20 KiB`), `luna-01-docs.json` (`3.0 KiB`), `data/knowledge/docs/*.md` | JSON + Markdown (`exo-mission-v2`, 5 phases, 23 tasks) | None | **Stage 03.** Strip multi-user/vault signatures if unused; keep deterministic DAG & safety notices. |
| **Mission Engine & Guard** | `backend/mission/schema.py`, `guard.py`, `versions.py`, `documents.py`, `__init__.py` | Python modules (`~132 KiB` total) | `pydantic`, `pypdf` | **Stage 03.** Decouple from `backend/security` account checks and FastAPI globals. |
| **Planetary Geodesy & Nav** | `backend/navigation/geodesy.py` (`9 KiB`), `gazetteer.py` (`31 KiB`), `positioning.py`, `service.py` | Python modules | `sqlite3`, `math` | **Stage 04.** Clean pure-Python geodesy (`Moon_2000` `R=1737400m`), already verified to `1.86e-9 m` vs 3D Cartesian. |
| **Resource Guard Engine** | `backend/resources/engine.py` (`44 KiB`) | Python module | `sqlite3` | **Stage 04.** Decouple from EXO account RBAC; reuse endurance & threshold math. |
| **Echo Link Engine** | `backend/communications/engine.py` (`29 KiB`) | Python module | `sqlite3`, WebSocket | **Stage 04/05.** Replace EXO user/account recipient checks with single-device + paired-client channel model. |
| **Black Box Recorder** | `backend/blackbox/__init__.py` (`11 KiB`) | Python module | `sqlite3`, `hashlib` | **Stage 04.** Align/unify with `journey.py` SHA-256 hash chain; preserve chain continuity. |
| **AI Retrieval & Limiting** | `backend/intelligence/retrieval.py`, `space_evidence.py`, `mission_answers.py`, `darm.py` | Python modules | `psutil`, `llama-server` | **Stage 03.** Merge deterministic `mission_answers` + `retrieval` with `QWEN-OPT` `ai_worker.py` turbo streaming; drop complex cgroup/vault coupling if simple RSS watchdog suffices (or keep optional Linux cgroup cap). |
| **Tests & Benchmarks** | `tests/backend/test_{geodesy_and_ingestion,gazetteer_and_nav,resource_guard,echo_link,mission_guard_v2,stage4_retrieval}.py`, `scripts/validate_geodesy.py` | Pytest + Python scripts | `pytest` | **Stages 03–04.** Port relevant unit tests after decoupling migrated modules from `auth_client` / vault. |

---

## 3. Existing UNO Q Device Assets (Preserved In-Place)
- `llama-server`: `/home/arduino/llama.cpp/build/bin/llama-server` (72,576 B + shared libs in `/home/arduino/llama.cpp/`)
- `LFM2.5-1.2B-Instruct-Q4_K_M.gguf`: `/home/arduino/exo-stage8a/data/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf`
- Retained calibrations (`/home/arduino/exo-stage8a/retained/calibration/`):
  - `bench_compass_cal.json` (`schema: 2`, `cal_status: VERIFIED`, `mounting_offset_deg: 137.34`, `329` inliers)
  - `touch_cal_v612.json` (`version: 2`, 5-point affine, `rmse: 5.938`)
  - `joy_cal.json` (`schema: 1`, 12-bit ADC, `deadzone: 450`, `trigger: 950`)
- Arduino libraries: `/home/arduino/Arduino/libraries/` (`Adafruit_ILI9341`, `Adafruit_GFX_Library`, `Arduino_RouterBridge`, `ArduinoJson`, etc.)
