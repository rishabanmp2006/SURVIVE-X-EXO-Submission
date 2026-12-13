# SURVIVE-X: EXO V2 — Six-Stage Implementation Plan

## Stage 01 — FOUNDATION (Current Stage)
- Audit `SURVIVE-X-QWEN-OPT` (`bfd5c73`) and `SURVIVE-X-EXO` (read-only).
- Initialize clean `SURVIVE-X-EXO-V2` repository with core documentation and exclusions.
- Inspect physical Arduino UNO Q (`1489185379`) services, storage, firmware, calibrations, and LLM binaries.
- Create consolidated V2 deployment workflow targeting `/home/arduino/survive-x-exo-v2` with preflight checks, service conflict detection, backup/rollback, and verified Python interpreter execution.
- Verify Mac test suite + simulator and UNO Q hardware/display/input integration.

## Stage 02 — LUNAR INTERFACE
- Implement Lunar Amber palette (`#08090D`, `#25211C`, `#FFB547`, `#FFD88A`, `#F5F2EA`, `#A69C8C`, `#42D392`, `#F58B36`, `#FF4545`) in `theme.py`.
- Generate and cache realistic lunar horizon & Earthrise 320×240 wallpaper (`neon_wallpaper.py` / `unoq_sketch` wallpaper header).
- Implement animated splash screen, 4-digit PIN lock/settings (salted hash + attempt throttling), horizontal 6-app carousel, Quick Settings overlay, and preserved QWERTY/symbols keyboard + chat bubbles using the proven Profile 3 renderer.

## Stage 03 — INTELLIGENCE
- Import `space_knowledge.sqlite`, NASA corpus, and `LUNA-01` mission/document package.
- Integrate deterministic `Mission AI` (exact approved instructions, checklist progress, explicit abstention) + `Knowledge AI` (`LFM2.5-1.2B-Instruct-Q4_K_M`, evidence-first retrieval with citations, Quick/Balanced ~50–100 tok/Detailed modes, streaming & cancellation, persistent conversation history).
- Enforce single shared exclusive `llama-server` worker (< 1.2 GB preferred RSS, 2 GB enforced cap).

## Stage 04 — MISSION SYSTEMS
- Implement `Navigation` (real QMC5883P Earth compass vs `lunar_exo.sqlite` + `Moon_2000` geodesy, offline lunar map, manual/simulated position, waypoints, RTB guidance, strict sensor vs simulation separation).
- Implement `Resource Guard` (O2, H2O, energy tracking, endurance, configurable thresholds, reading history).
- Implement `Echo Link` (persistent inbox/outbox, quick & priority incident reports, store-and-forward with real ACK status).
- Implement `Black Box` event recorder and Quick Settings `Contingency Mode`.

## Stage 05 — MISSION CONTROL
- Add lightweight FastAPI backend + responsive Lunar Amber web dashboard sharing persistent SQLite state with handheld.
- Implement full Mission Builder, PDF/TXT uploads, procedure/resource/waypoint management, web AI, Echo Link, Black Box, and device monitor.
- Implement revocable device pairing (no multi-user accounts), local Wi-Fi hotspot (`nmcli`/AP where supported) with LAN fallback, and offline two-phone demonstration.

## Stage 06 — FLIGHT CHECK
- Full physical acceptance on Arduino UNO Q (cold boot, PIN lock, touch/joystick/encoder, compass, AI memory/thermals, store-and-forward two-phone demo, power-cycle persistence, rollback recovery, competition rehearsal).
