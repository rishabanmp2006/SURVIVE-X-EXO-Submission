# Stage 04 · Mission Systems audit

**SURVIVE-X: EXO V2 · Team SyMbioTe · 6 December 2026**

**PASS** for the software gate into Stage 05. **PENDING** for physical acceptance on the deployed host build.

## Initial implementation and findings

The working tree contained Stage 02 and Stage 03 work in progress and no Stage 04 completion report. The carousel still opened the inherited Earth navigation app. Resource Guard, Echo Link and Contingency Mode were placeholders. The System “Black Box” entry pointed to the inherited journey recorder. The existing compass, calibration, mission guard, retrieval engine, renderer, PIN and inference worker provided the foundation.

| Check | Result | Evidence |
| --- | --- | --- |
| Lunar Navigation | PASS | Copied the read-only IAU/USGS landmark catalog from EXO V1. SQLite integrity passed with 9,087 named features and 28 landing sites. Verified coordinates, Moon_2000 distances and bearings, antimeridian behavior, and restart persistence for manual/simulated position, target, saved waypoints and return estimates. The 320×240 plot uses signed east longitude. |
| Earth compass and calibration | PASS for retained integration · PENDING on this build | Navigation exposes the existing Earth compass and calibration tools separately. The installed service reported valid MCU magnetometer telemetry over USB. On-device heading and calibration acceptance remains an operator check. |
| Resource Guard | PASS | Verified L/mL and Wh/mWh conversions, thresholds, source labels, 30-minute staleness, missing/invalid input handling, history and the limiting-resource estimate. Manual and simulated entries are estimates. |
| Echo Link | PASS | Queued messages survive process exit and restart. Duplicate sends preserve the original message ID. Receiver acknowledgement is the only action that changes delivery status. Browser confirmation is covered in the Stage 05 report. |
| Black Box | PASS | The operational timeline retains the latest 2,000 events in recorded order. Native viewer shows sequence and category. PINs, session tokens and pairing codes are excluded from operational events. |
| Contingency Mode | PASS | Quick Settings opens the incident console. An incident stores its reviewed procedure steps, records its lifecycle and queues a priority report for Control. It reads the shared return estimate, resources and delivery status. Opening without a linked procedure produces an explicit unavailable state. Verified closure and recovery. |
| AI discoverability | PASS in software · PENDING physically | Both modes expose chat options, quick questions, history, source references, answer length, clear and stop. Mission AI retains the deterministic checklist and progress recovery. Scoped conversation ownership prevents web clients from changing handheld chats. |
| Inference ceiling | FAIL on the starting unit · PASS for staged configuration | The original unit reports `MemoryMax=infinity`. Its 2 GiB setting was a sampled RSS check. The new systemd unit sets `MemoryMax=2G` and `MemorySwapMax=0` for the app and inference subprocess together. On-device verification of the active unit is pending activation. |

The native 320×240 captures below were produced from the handheld UI offscreen using explicitly simulated demonstration inputs.

| Screen | Capture |
| --- | --- |
| Lunar Navigation | [Navigation](docs/screenshots/stage04/navigation.png) |
| Resource Guard | [Resource Guard](docs/screenshots/stage04/resource-guard.png) |
| Incident workflow | [Contingency Mode](docs/screenshots/stage04/contingency.png) |
| Event viewer | [Black Box](docs/screenshots/stage04/black-box.png) |

## Physical acceptance

After applying the [Stage 05 host release](STAGE_05_MISSION_CONTROL_REPORT.md), verify PIN lock, splash and carousel motion. Enter supplied lunar coordinates, select an IAU landmark and compare the displayed return estimate with Mission Control. Check rotation and calibration in the Earth compass. Save manual and simulated resource readings, open an incident from Quick Settings, review its procedure, acknowledge its report from Control and close it. Complete a checklist task and restart. Verify that progress, readings, incident history and acknowledgements persist. Confirm source viewing, stop and scrolling during real inference.
