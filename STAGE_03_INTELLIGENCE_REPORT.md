# STAGE 03 — INTELLIGENCE REPORT

**Product:** `SURVIVE-X: EXO` (V2 Clean Rebuild)  
**Team:** `SyMbioTe` — *INTELLIGENCE. BEYOND EARTH.*  
**Target Hardware:** Arduino UNO Q (`QRB2210` ARM64, 4 GB RAM + `STM32U585` MCU, 320×240 SPI TFT, ADB serial `1489185379`)  
**Scope:** Host-software Stage 03 implementation (Mission AI, Knowledge AI, scoped offline retrieval, shared exclusive `LFM2.5-1.2B-Instruct-Q4_K_M` worker, persistence, Mac tests, and live UNO Q benchmarks). **No MCU firmware changes were required.**

---

## 1. Migrated Knowledge & Mission Datasets

All datasets were copied cleanly from `/Users/kavya/SURVIVE-X-EXO` (left untouched) into `/Users/kavya/SURVIVE-X-EXO-V2/data/` without rebuilding existing valid FTS5 indices or retaining terrestrial survival answers as the default space library:

| Dataset | Location in V2 | Size | Integrity & Counts | Source / Scope |
| :--- | :--- | :--- | :--- | :--- |
| **Space Knowledge Corpus** | [data/knowledge/space_corpus/space_knowledge.sqlite](file:///Users/kavya/SURVIVE-X-EXO-V2/data/knowledge/space_corpus/space_knowledge.sqlite) (+ `sources_manifest.json`, `ingestion_report.json`) | `3.0 MiB` | `PRAGMA integrity_check = ok`, **13 documents**, **1,673 FTS5 passages** | Public NASA NTRS documents (`PUBLIC_USE_PERMITTED`), `SPACE_KNOWLEDGE` scope only |
| **NASA Secondary Passages** | [data/knowledge/nasa/passages.sqlite](file:///Users/kavya/SURVIVE-X-EXO-V2/data/knowledge/nasa/passages.sqlite) (+ `manifest.json`) | `536 KiB` | `PRAGMA integrity_check = ok`, **482 FTS5 passages** | 7 NASA BSF / TM documents (`SPACE_KNOWLEDGE_AI`) |
| **Active Mission Package (`LUNA-01`)** | [data/missions/luna-01.json](file:///Users/kavya/SURVIVE-X-EXO-V2/data/missions/luna-01.json) | `20 KiB` | `exo-mission-v2`, **5 phases**, **23 tasks**, **3 contingency procedures** | Fictional lunar south-polar analogue demonstration |
| **Mission Documents (`LUNA-01`)** | [data/missions/luna-01-docs.json](file:///Users/kavya/SURVIVE-X-EXO-V2/data/missions/luna-01-docs.json) & `data/knowledge/docs/*.md` | `3.0 KiB` + `4` MD files | **4 mission documents** (`DOC-LUNA01-OPS`, `INST`, `FAULT`, `RET`) | `MISSION_ONLY` scope (editable JSON format for Stage 05) |

---

## 2. Actual Implementation & Reused Components

- **Scoped Retrieval ([exo_retrieval.py](file:///Users/kavya/SURVIVE-X-EXO-V2/exo_retrieval.py)):** Adapted from EXO V1 `retrieval.py` for standalone disk-backed read-only SQLite FTS5 (`?mode=ro`) with strict scope isolation (`search_space` vs `search_mission_documents`) and term-overlap abstention gating.
- **Deterministic Mission Core & Guard ([exo_mission.py](file:///Users/kavya/SURVIVE-X-EXO-V2/exo_mission.py)):** Adapted from EXO V1 `mission/guard.py` and `mission_answers.py` without FastAPI/vault dependencies; evaluates prerequisites, `any_prerequisite_of`, `activation_condition`, and `conditional_rules`, executes verbatim deterministic emergency/task lookups, and saves progress atomically (`tempfile` + `os.fsync` + `os.replace`) to `exo_mission_state.json`.
- **Persistent AI Store ([exo_store.py](file:///Users/kavya/SURVIVE-X-EXO-V2/exo_store.py)):** SQLite WAL store (`exo_ai_history.sqlite`) persisting Knowledge AI and Mission AI conversations, messages, citations, and answer-length preferences (`quick`, `balanced`, `detailed`).
- **Shared Exclusive Inference Worker ([ai_worker.py](file:///Users/kavya/SURVIVE-X-EXO-V2/ai_worker.py)):** Reused `SURVIVE-X-QWEN-OPT` Stage 6.6.5.1 `ChatWorker` (`llama-server` streaming, `cancel()`, `idle_timeout`) extended with:
  - `submit_exo()` for scoped Knowledge/Mission prompts (disabling terrestrial `FIELD_NOTES`/`WATER_FACTS`/`FIRST_ACTIONS` in EXO mode).
  - Answer length presets: `quick` (`40` max tokens, target 20–40), `balanced` (`96` max tokens, target 50–100 default), `detailed` (`192` max tokens, target 100–200).
  - `release()` on leaving AI screens (`ASSISTANT_INFO` / `MISSION_AI`) to terminate `llama-server` and recover RAM.
  - Cross-platform RSS monitoring (`_read_proc_rss_kb` + `check_memory_ceiling`) enforcing a hard **2 GiB** (`2,097,152 KiB`) ceiling.
  - Fast background force-kill fallback (`0.35s`) in `cancel()` so prompt-eval interruption finishes in `< 0.5s` without blocking the UI thread.
- **UNO Q Runtime Baseline ([unoq_app.py](file:///Users/kavya/SURVIVE-X-EXO-V2/unoq_app.py), [exo-v2.service](file:///Users/kavya/SURVIVE-X-EXO-V2/deploy/unoq/exo-v2.service)):** Configured defaults `SURVIVEX_AI_THREADS=3`, `SURVIVEX_AI_CTX_SIZE=1024`, `SURVIVEX_AI_BATCH_SIZE=64`, `SURVIVEX_AI_UBATCH_SIZE=32`, `SURVIVEX_AI_PARALLEL=1`, resolving `/home/arduino/survive-x-exo-v2/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf` (`698M` regular file).

---

## 3. Mission AI & Knowledge AI Handheld Functionality

- **Mission AI ([handheld.py](file:///Users/kavya/SURVIVE-X-EXO-V2/handheld.py), `Screen.MISSION_AI`):**
  1. **Ask Mission AI:** Scoped `LUNA-01` chat using deterministic lookup for critical procedures/tasks/progress and scoped LFM explanation over `LUNA-01` docs only (explicit abstention when absent; never substitutes general space corpus).
  2. **Emergency Procedures:** Deterministic step-by-step viewer (`CONT-SXP01-FAULT`, `CONT-SXP01-STOW`, `CONT-COMM-BLACKOUT`) with `Previous`, `Next Step`, `Exit`, trigger conditions, and `doc_refs`.
  3. **Mission Tasks:** Guided 23-task checklist with deterministic Mission Guard status (`AVAILABLE`, `COMPLETED`, `LOCKED`, `NOT_APPLICABLE`), lock reasons, outcome selection (`READY` / `FAULT_DETECTED`), and restart persistence.
  4. **Mission Documents:** Browse & scroll all 4 `LUNA-01` documents with section headings and versions.
  5. **Mission Progress:** Completion percentage, status counts, next task, and confirmed progress reset.
- **Knowledge AI ([handheld.py](file:///Users/kavya/SURVIVE-X-EXO-V2/handheld.py), `Screen.ASSISTANT_INFO`):**
  - Reuses Lunar Amber chat bubbles and full-screen QWERTY/symbols keyboard.
  - Supports New Conversation, Recent Conversations (`History`), 3 Quick Questions, Answer Length cycling (`Quick` / `Balanced` / `Detailed`), streaming tokens, `Cancel`, and `Clear` with confirmation modal.

---

## 4. Retrieval Quality & Automated Tests (Mac)

- **Python Unit & Integration Suite (`.venv/bin/python -m unittest discover -s tests -t .`):**
  - **PASS:** `307` tests ran in `16.607s` (`304` passed, `3` skipped: `test_installed_snapshot_offline_concurrent_readers`, `test_real_snapshot_aliases_and_regional_poi_boundary`, `test_trek` — skipped because optional multi-GB GeoNames `places_world.db` is not installed).
  - Includes new [tests/test_stage03_intelligence.py](file:///Users/kavya/SURVIVE-X-EXO-V2/tests/test_stage03_intelligence.py) (`6/6` passed): space corpus retrieval (5 topics) & off-topic abstention (3 unsupported queries), Mission Guard conditional branching (`L01-P3-02` `FAULT_DETECTED` -> `L01-P3-03A` `NOT_APPLICABLE` & `L01-P3-03B` `AVAILABLE`), restart recovery, Mission AI scope isolation, UI flows & 320×240 `MAX_CHUNKS` bounds, length persistence, worker `release()`, concurrent rejection, and 2 GiB memory limit enforcement.
- **Browser JS Suites (`node tests/test_browser_compass.mjs`, `node tests/test_rescue.mjs`):** **PASS** (`exit 0`).
- **Asset Integrity (`deploy/unoq/check_assets.py`):** **PASS** on both Mac and UNO Q (`LFM2.5-1.2B-Instruct-Q4_K_M.gguf` valid on UNO Q).
- **Render & IPC Benchmark (`tools/benchmarks/render_stage663.py`):** **PASS** — `home_full` p95 `11.644 ms`, `transition` `0.331 ms`, `keyboard_full` `0.334 ms`, `typing` `0.329 ms`, `missed_keyboard_actions=0`, `peak_rss_native=49,774,592` B.

---

## 5. Actual UNO Q Hardware Inference Measurements (`1489185379`)

Executed directly on the UNO Q (`ARM64`, `/home/arduino/llama.cpp/build/bin/llama-server`, `LFM2.5-1.2B-Instruct-Q4_K_M.gguf`, `-t 3 -c 1024 -b 64 -ub 32 --parallel 1`) completely offline:

| Query / Check | Mode / Length | Retrieval (ms) | Startup (s) | TTFT (s) | Gen Rate (tok/s) | Tokens | Total (s) | Peak RSS (MB) | Concurrent Rejected |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| *"What are lunar regolith dust hazards?"* | Knowledge / Balanced | `37.63` | `2.102` (cold) | `18.128` | `3.77` | `45` | `29.808` | `754.3` | Yes |
| *"What are CO2 limits in a space habitat?"* (3 passages) | Knowledge / Quick | `41.11` | `0.001` (warm) | `62.165` | `3.53` | `40` | `73.224` | `757.7` | Yes |
| *"What are CO2 limits in a space habitat?"* (2 passages, optimized) | Knowledge / Quick | `34.92` | — | `41.386` | `3.71` | `40` | `51.912` | `754.2` | — |
| *"Explain SXP-01 readiness evaluation in LUNA-01"* | Mission / Balanced | `15.47` | `0.001` (warm) | `37.612` | `3.72` | `17` | `41.908` | `764.5` | Yes |

- **Thermal Telemetry:** CPU thermal zones rose from `[39.9, 37.1, 37.7, 39.3] °C` before inference to `[51.6, 49.0, 48.7, 51.2] °C` after sustained multi-query inference.
- **Memory Enforcement:** Observed peak `llama-server` RSS was `754.2–764.5 MB` — well under both the `1.2 GB` preferred target and the `2 GiB` (`2,048 MiB`) enforced ceiling.
- **Cancellation & Worker Lifecycle:**
  - After adding the `0.35s` force-kill fallback in `cancel()`, cancelling mid-stream dropped from `10,039.2 ms` to **`446.3 ms`** (`STATUS: CANCELLED`).
  - `w.release()` terminated `llama-server` cleanly with **zero orphan processes** remaining.

---

## 6. Deployment & Remaining Blockers

- **Staged on UNO Q (`1489185379`):** `./deploy/unoq/stage_v2_adb.sh 1489185379` pushed `3,137,011` bytes into `/home/arduino/survive-x-exo-v2` and passed Python `3.13.5` `.venv` import checks (`exo_auth`, `exo_retrieval`, `exo_mission`, `exo_store`) and `unoq_app.py --check`.
- **Single Privileged Command Required (Service Restart Only — No MCU Flash Needed):**
  ```bash
  adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2/deploy/unoq/deploy_v2_unoq.sh --skip-firmware'
  ```
- **Remaining Blockers / Physical Acceptance Pending:**
  1. Interactive `sudo` password is required to restart `exo-v2.service` with the updated Stage 03 runtime and `SURVIVEX_AI_THREADS=3` environment.
  2. Physical on-device operator verification of Mission AI (menu, emergency procedures, task checklist, documents, progress, scoped Q&A) and Knowledge AI (streaming, cancel, keyboard, length toggle, history) on the 320×240 SPI touchscreen remains pending after service restart.
