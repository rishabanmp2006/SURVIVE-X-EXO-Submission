# SURVIVE-X EXO · Operator card

## Before judges arrive

Have the owner review the existing live AEGIS incident. Its records include a legacy incident, position loss and a communications outage. None was marked simulated. Restore actual contact and check position. Close only after review and appropriate confirmation. If this is still an active emergency, defer the exercise. Never force a reset to make the screen look nominal.

Use the approved installation procedure in RELEASE.md before the event. Leave the signed JSON on the laptop. Do not import it during setup. Power on normally, unlock with the existing PIN and connect the phone location feed. Hold the joystick for Home outside security and calibration flows. Turn the encoder to select a card or move focus, then press the joystick once. Press the encoder for Back inside ordinary menus. On the keyboard, move with the joystick, press to enter each key and select Send for questions.

Open Settings → Pair device → Authorize browser. On the same local network open the displayed address on port 8765. Choose Mission Control (Ground) and enter the temporary code privately. Keep the tab open. If authorizing again, issue a fresh code. Use the existing paired control browser for live receipts.

## Five stages

1. **Science.** Home → Mission → Knowledge AI → Options → Quick questions. Select **Why is lunar dust dangerous?** Point out the equipment and inhalation hazards and the NASA source. Repeat through Options with **Why are lunar nights so cold?** or **Why is Shackleton crater important?** These are offline retrieval results. See ANSWERS.md for the full text. The local model handles other supported questions and can be much slower.
2. **New mission.** First show the existing mission name or no mission on the handheld. In the browser open Mission → Import mission package. Select **LUNA-07.json**, not the Markdown reading copy. Check LUNA-07, revision 1 and one document. Open View Document. Choose Save & Validate Mission, tick the review box, then Deploy to Handheld. Home → Mission → Mission AI → Options → Quick questions. Select the mission name, commander and base questions in turn. Show Orion and HAB-07 with the document section. Select Ask LUNA-07, enter **What is the oxygen warning threshold?** and Send. Show 40 simulated units. Ask **What is the maximum operating temperature of EXR-02?** Expect “Not specified.” The mission was indexed without retraining. If already imported, load the saved draft instead of overwriting it. Use a fresh test profile for a first-import rehearsal.
3. **Earth.** Home → Navigation. Use Menu → Mode if needed to show Earth Radar. Check position quality and freshness on the position screen before demonstrating guidance. Choose Set base only at an intended base with a trusted fix. Near → Hospital → choose a real entry → Set destination. Menu → Turn Arrow uses the same destination. Back → Earth Compass. If disturbed or stale, keep the invalid indication visible. Use Search on radar, type **Tokyo**, select Save and open the result. Show the straight-line distance and bearing, not road directions. Return selects the saved base. For an additional saved place use Menu → Find Place, open a result and choose its save action. Without a valid fix demonstrate offline name search only. Worldwide geographic names do not imply worldwide hospital coverage.
4. **Contingency.** Ground browser → System & Training → Start expedition. Home → Mission → Resources. Verify SIM and 120 training units. In the browser select Resource warning. Show oxygen at 39 and no invented endurance. Select Communication blackout. Home → AEGIS. Check the SIM header and both conditions. Rotate to the highlighted Verify Incident and press the joystick. Open Checklist. Confirm each step only after performing it. Record the time, review readings and identify missing information including position. Step four prepares the draft. At step five review the report, then confirm. Step six explicitly approves queuing. Stop at step seven. Home → ECHO shows the local queue. In the browser choose Restore link and read the received report. Choose Acknowledge receipt, then Restore resources. Home → AEGIS → Checklist. If returned to step one use Next until step seven. Confirm only when delivery shows acknowledgement. Select Review & Resolve after the conditions have cleared. Home → Mission → Black Box. Show the sequence from detection to acknowledgement and resolution using Next. End and archive in the browser and confirm. Start expedition again for a clean repeat. The outage affects an isolated application channel over the working local connection.
5. **Visual demonstration.** Home → Exploration → ATLAS. Move the joystick to rotate, turn the encoder to zoom and press it for the body menu. Hold joystick for Home. Exploration → ODYSSEY → Start. Turn the encoder for thrust, steer left/right, up for cockpit, down for chase. Short joystick press pauses or resumes. Encoder press opens the flight menu for Retry. Hold joystick for Home.

## Recovery during the demonstration

- A signature mismatch means the file changed. Use the original JSON. A reviewed checksum mismatch means the draft changed. Reload and review it.
- On loss of the exercise receiver, leave the message queued. Reopen System & Training with the paired management browser. Restore the exercise link, wait for the received report and explicitly acknowledge. Refresh if a control timed out. Never announce delivery on the strength of a send attempt.
- If power fails during training, the exercise SQLite file remains in the exercises directory. Automatic reattachment after a service restart is not provided. Review archived evidence before starting another run.
- If a live alert appears, exit training and inspect live AEGIS. The Incidents dashboard stays live. Use System & Training for exercise events. No simulated action resolves a live alert.
- If graphics fail, hold Home and return to mission or navigation. Do not adjust clocks, recalibrate on stage or restart the router.

## What each application contributes

| Application | Demonstrable value |
|---|---|
| AEGIS | Correlates observations, asks for human verification and tracks a checklist and report. |
| Knowledge AI | Finds general science evidence offline and has a local language model fallback. |
| Mission AI | Answers from the selected package, cites documents and identifies missing data. |
| Navigation | Searches disk-backed names and regional facilities, checks fix quality and gives direct bearings. Space coordinates remain separate. |
| ECHO | Persists messages during outages and distinguishes an attempt from a receiver acknowledgement. It requires a transport. |
| Resource Guard | Tracks quantities, explicit input sources, consumption and thresholds. Unknown rates give no endurance forecast. |
| Black Box | Reconstructs an incident from ordered, timestamped records and retains diagnostic history. |
| ATLAS | Explores nine celestial bodies with cached local data and native rendering. |
| ODYSSEY | Demonstrates interactive 3D rendering and deterministic landing physics. |
| Settings / Mission Control | Handles pairing, access, device configuration, indexed import, training and diagnostics. |

The expedition is invented analog training. Its limits and exercises carry no flight or life-support certification.
