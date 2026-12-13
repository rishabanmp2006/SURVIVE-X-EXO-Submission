# SURVIVE-X: EXO V2 — Approved Product Specification

- **Product:** SURVIVE-X: EXO
- **Team:** SyMbioTe
- **Tagline:** `INTELLIGENCE. BEYOND EARTH.`
- **Target Hardware:** Arduino UNO Q (Qualcomm QRB2210 ARM64 + STM32U585 MCU, 4 GB RAM, 32 GB eMMC), 2.8" ILI9341 320×240 SPI TFT + XPT2046 resistive touch, analog joystick, rotary encoder, QMC5883P I2C compass.
- **Primary Product:** Physical standalone handheld unit (normal operation must not require a Mac or internet). Web and mobile interfaces are supplementary.

---

## 1. Visual Design & Interaction
- **Theme:** Premium Lunar Amber
  - Deep-space background: `#08090D`
  - Panel color: `#25211C`
  - Primary amber: `#FFB547`
  - Secondary gold: `#FFD88A`
  - Main text: `#F5F2EA`
  - Muted text: `#A69C8C`
  - Operational green: `#42D392`
  - Warning orange: `#F58B36`
  - Critical red: `#FF4545`
- **Wallpaper:** Realistic lunar horizon and Earthrise cached wallpaper.
- **UX Components:** Preserve original SURVIVE-X visual quality, animations, vector icons, chat bubbles, full-screen QWERTY + symbols keyboard, animated splash screen, Quick Settings overlay, and an animated horizontal 6-application carousel.

## 2. Authentication & Pairing
- Single 4-digit PIN required on cold boot and manual lock (no usernames or multiple operator accounts, no repeated login during normal operation).
- Allow PIN change or disable through System settings.
- Salted PIN hash + attempt throttling.
- No mandatory encrypted volume / `gocryptfs` storage unlock workflow.
- Web clients use simple revocable device pairing with persistent sessions.
- Prototype uses fictional mission data (`LUNA-01`).

## 3. Six Core Handheld Applications
1. **Mission AI:** Mission-specific questions, emergency procedures, mission tasks and guided checklists, mission documents, mission progress, exact approved instructions for critical procedures, grounded LFM explanations for ordinary mission questions, and explicit abstention when supporting information is unavailable.
2. **Knowledge AI:** Offline general space knowledge using `LFM2.5-1.2B-Instruct-Q4_K_M`, evidence-first retrieval with source citations, streaming generation and cancellation, persistent conversation history, quick/balanced (~50–100 tokens default)/detailed lengths, shared exclusive inference engine with Mission AI (preferred < 1.2 GB, enforced max 2 GB, no simultaneous independent model instances).
3. **Navigation:** Real Earth compass via verified QMC5883P hardware, lunar landmark search (`lunar_exo.sqlite`), offline lunar map/plotting, manual and simulated lunar position inputs, distance & bearing to selected targets, saved waypoints and return-to-base guidance. Strict separation between real Earth sensors and lunar simulation (never present Earth GNSS/compass as actual lunar positioning).
4. **Resource Guard:** Oxygen, water, and electrical energy tracking — remaining quantities, capacities, consumption rates, estimated remaining time, limiting-resource mission endurance, configurable thresholds, reading history, and clearly marked manual/simulated telemetry.
5. **Echo Link:** Mission Control and crew messaging channels, persistent inbox/outbox, quick reports and priority incident reports, store-and-forward with real receiver acknowledgement delivery status, EXO-hosted password-protected local Wi-Fi hotspot where supported with existing local network fallback, and offline two-phone demonstration.
6. **System:** Device status, hardware diagnostics, existing calibration tools (5-point touch, joystick, 8-sector compass), Black Box operational event recording, mission info, AI settings, connectivity, appearance, PIN management, safe shutdown/restart, and About EXO / Team SyMbioTe.

## 4. Contingency Mode & Web Dashboard
- **Contingency Mode:** Accessible through Quick Settings only. Integrates relevant mission procedures, resource estimates, navigation, incident reporting, and Black Box events; supports fictional incident simulations; never independently controls life-support hardware or invents emergency procedures.
- **Web Dashboard:** Responsive Lunar Amber interface providing full Mission Builder, mission creation/editing, PDF/TXT uploads, procedure/checklist management, resource configuration, lunar map & waypoint management, both AI interfaces, Echo Link, Black Box, and device monitoring over shared persistent backend state with simple device pairing.

## 5. Persistence
Persist mission data, documents, task progress, conversations, resources, waypoints, messages, Black Box records, calibration, and settings locally without silent data loss.
