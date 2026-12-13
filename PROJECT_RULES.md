# SURVIVE-X: EXO V2 — Engineering Rules & Policies

1. **Strict Source Repository Immutability:**
   - `/Users/kavya/SURVIVE-X-QWEN-OPT` and `/Users/kavya/SURVIVE-X-EXO` are strictly read-only.
   - Never modify, rename, delete, reset, write bytecode (`__pycache__`) into, or commit anything inside either source repository.
2. **Foundation-First Hardware Continuity:**
   - Adapt the proven `SURVIVE-X-QWEN-OPT` (`bfd5c73`, tag `v6.6.5.1`) hardware, rendering, calibration, and deployment pipeline rather than rewriting from scratch.
   - Only modify proven hardware/bridge/firmware code when a reproducible defect or explicit V2 requirement justifies it.
   - Prefer the reliable `sx_part` v1 Profile 3 transport initially; do not introduce unproven transport rewrites for theoretical speed.
3. **Simplicity & Resource Discipline:**
   - No mandatory `gocryptfs` encrypted storage unlock, no multi-user account vault, no unnecessary microservices, no Docker/Node.js runtime on the UNO Q.
   - Enforce a single shared exclusive `llama-server` inference engine (preferred < 1.2 GB RSS, hard limit <= 2.0 GB).
4. **Honesty & Telemetry Integrity:**
   - Never fabricate sensor readings, AI answers, progress indicators, or physical test results.
   - Clearly distinguish automated/telemetry checks from operator-observed physical hardware checks.
   - Strictly separate real Earth hardware sensors (QMC5883P, wireless GNSS) from fictional/simulated lunar positioning and resource telemetry.
5. **Deterministic Safety:**
   - Mission procedure execution, prerequisite DAG validation, geodesic math (`Moon_2000` `R = 1,737,400.0 m` for lunar vs WGS84/Earth for terrestrial), resource endurance, and Black Box logging must remain deterministic and never depend on an LLM.
6. **Non-Destructive Deployment & Rollback:**
   - Deploy V2 into `/home/arduino/survive-x-exo-v2` on the UNO Q (`/home/arduino` partition), leaving existing `/home/arduino/survive-x-exo` and `/home/arduino/exo-storage` intact.
   - Preserve existing board calibration files and model weights; always create backups and verify Python module imports as the target user before enabling services.
