# Echo Link 2.0 acceptance report

**Software acceptance passed on the Mac. UNO Q deployment and physical acceptance are pending.** The operator previously verified that the installed EXO dashboard and messaging worked over the mobile hotspot. During this upgrade, ADB listed no devices and explicitly reported that serial `1489185379` was unavailable. The current board IP and the behavior of this release on the physical TFT could not be verified.

## What changed

- The native Echo Link menu opens Communication Status, Messages, Mission Status Report, Blackout Recovery, Emergency Beacon, Offline QR Transfer and Quick Connect. Contingency Mode also opens the beacon.
- The dedicated local browser terminal lives at `/e` on the same port 8765 as the dashboard. A handheld invitation grants one browser a Crew or Mission Control identity. The existing management dashboard can revoke it. Guests can use communications APIs only.
- Preview captures the current Mission Core, Navigation, Resource Guard and contingency state. The saved packet includes its own ID, time, task states, phase, manual crew status, navigation source and validity, reading ages, resource estimates, warnings and incident reference. Unknown and stale inputs retain their labels. Editing the handheld notes or manual crew status generates a new preview. Confirmation queues the displayed snapshot.
- Emergency reports have priority. In a mixed pending queue the scheduler offers three emergency items per ordinary item while both classes have backlog. The browser records when it receives an item and has a separate acknowledgement action. Retries use the original ID. The terminal retains offline submissions, exposes retry status and records definitive request rejections as failures.
- The first authenticated Control terminal establishes the monitored receiver identity. A different paired browser cannot close its outage while that identity remains authorized. Structured reports queued for an established Control identity and recovery receipts are bound to its device ID. Crew and handheld messages retain the original shared-channel behavior.
- Contact, outages, frozen reports, send attempts and receipts are kept in the existing SQLite database. Restoring contact finalizes the outage and queues its recovery report in one transaction. The summary includes the outage interval, recorded activity by category, current mission and resource state, and open incident references. The Black Box retains its existing 2,000-event limit. A restart crossing the interval, a retained-history gap or detectable clock uncertainty marks the history incomplete.
- Local endpoint monitoring starts after the first successful Control heartbeat. Defaults are five seconds between terminal heartbeats and 25 seconds before declaring a blackout. The service monitor also checks approximately every five seconds. `EXO_ECHO_HEARTBEAT` and `EXO_ECHO_TIMEOUT` configure seconds, with a minimum timeout of three heartbeat intervals. Same-process expiry uses monotonic time. Cross-process timestamps use the host clock.
- The existing MCU accepts 320 parsed primitives in at most 128 packed chunks. The host encoder now checks both limits in their corresponding units. This permits readable optical packets without firmware changes.

## Quick Connect

1. Keep the UNO Q and phone on the existing mobile hotspot. Open **Echo Link → Quick Connect** on the handheld.
2. Select **Invite Crew** or **Invite Control**. Scan the displayed QR within two minutes. It contains the current Wi-Fi IPv4 address and a one-use invitation. The terminal removes the invitation from the address bar.
3. Save the terminal URL on that browser. Returning to the same address reuses its revocable cookie. Use a different browser or browser profile for the second identity. An already-authorized browser keeps its existing identity when it opens the terminal.
4. Open the Mission Control terminal and check the handheld’s **Communication Status**. A Wi-Fi address alone cannot establish Control presence. If the page fails to load, compare the phone’s hotspot connection with the handheld’s current address and check whether the hotspot permits peer traffic.
5. A management browser can revoke a terminal under **System → Paired devices**. The dashboard’s existing handheld pairing workflow remains available. Clearing cookies or moving between IP-address origins can require a new invitation. Keep the original Control session for an ongoing demonstration and for reports addressed to it.

## Fictional LUNA-01 demonstration

Use the active LUNA-01 demonstration mission. These steps write real progress to the selected mission.

1. Open independent Crew and Mission Control terminals. Confirm Control contact on the handheld. Close the Control tab or disconnect that device. Keep Crew open.
2. Wait for the configured timeout and the next monitor check. Open **Blackout Recovery** and inspect the start time. A brief refresh within the timeout should resume the session without a new interval.
3. In **Resource Guard → Power → Simulate**, enter a demo reading, for example `12 250 12` for quantity, capacity and hourly consumption. In **Mission AI**, complete an available task. Open a fictional equipment incident through **Quick Settings → Contingency Mode**.
4. Open **Emergency Beacon → Equipment malfunction**. Review the snapshot, optionally add a short description, and **Confirm to Control**. The receiver is away and the report stays queued.
5. Generate a status preview under **Offline QR Transfer** and confirm public display. Scan it with a nearby phone while that phone is disconnected from the hotspot.
6. Reopen the original Control terminal. Review the emergency card and automatic recovery summary, then select **Acknowledge receipt** on each. Check the sender’s receipts and the communication timeline. **Blackout Recovery → Preview recovery** reopens the most recent summary. **Retry pending recovery** reoffers the existing ID. Earlier reports remain in message history.

## Optical transfer

Select **Show public data QR** only when ready to share the snapshot with nearby cameras. The first page carries a compact plain-text summary. **Next** exposes the full report ID, UTC timestamp, mission name, position and source, resource details and incident information. If fields exceed the density budget, the summary directs the scanner to detail pages. The compact format identifies omitted notes, task lists and event detail. The phone’s ordinary QR reader can display the payload offline. This workflow reads a report snapshot and has no delivery or receipt side effect.

The rendered first page of the captured LUNA-01 example used 37×37 modules, three native pixels per module, a four-module quiet zone and level L error correction. An independent Apple Vision scan recovered the report reference, UTC, mission ID, three simulated readings, validity, incident status and lunar position. Each page passed the host’s physical-protocol frame encoder.

## Acceptance and benchmarks

| Check | Observed result |
|---|---|
| Python regression suite | 325 tests, 322 passed, three existing optional GeoNames skips. Includes focused Echo Link tests and independent native QR decoding on macOS. |
| Two independent Chromium sessions | Separate cookie stores redeemed Crew and Control invitations. Control navigated away. Crew queued an equipment report. The original Control session reopened without login, received the emergency and recovery cards and acknowledged receipt. Crew saw the receipt. |
| Blackout detection | With 2-second heartbeats and a 6-second timeout, the blackout was present at the 9.0-second observation after disconnect. The check was sampled and does not establish the exact transition instant. |
| Recovery delivery | 71 ms from reopening the local Control terminal to the recovery card appearing in the second browser run. USB, radio and phone rendering latency are outside this measurement. |
| Persistence and fairness | Tests reopened the subsystem over the same database during an outage and after generation, replayed the send, retried recovery and verified one report per interval. A different Control identity could neither retrieve nor acknowledge the directed recovery report. The scheduler served an ordinary item fourth in a mixed backlog. |
| Report generation | 2.32 ms median for 16 persisted previews on the Mac with populated simulated telemetry. |
| Actual AI concurrency | The existing local LFM2.5-1.2B-Instruct Q4_K_M worker completed inference. Across 53 samples during generation, report creation took 3.09 ms median. Handheld tick plus native frame construction took 0.092 ms median and 1.29 ms maximum. This excludes physical display transfer. |
| QR generation | 49.9 ms for the complete cold optical page set in the concurrent-inference sample. Reopening the same snapshot uses cached results. |
| Application memory | Mac process peak RSS was 79.5 MiB during the browser/render harness and 50.0 MiB in the separate concurrent-inference harness. These are host application measurements, excluding the separate model process. The existing UNO Q service memory cap was preserved. |
| Authorization | Tests covered expiry, single use, revocation, fixed guest endpoints, rejection of cross-endpoint sends and denial of dashboard management APIs. |
| Hardware and network | This release was exercised on local loopback and with a native-resolution simulator. Two phones on the actual hotspot, scan distance and glare on the TFT, physical controls, device inference performance and board activation remain physical acceptance items. |

The beacon queues a local priority incident report. Delivery requires a local receiver. The prototype provides no RF distress transmission or external emergency-service contact. A stopped application cannot record events that occurred outside it. If the receiver identity is revoked, already directed packets retain their original recipient. Authorize the replacement and explicitly create a new report if needed.

## Captures

| Native 320×240 | Browser |
|---|---|
| [Echo Link menu](docs/screenshots/echo-v2/handheld.png) | [Quick Connect terminal](docs/screenshots/echo-v2/quick-connect-terminal.png) |
| [Offline mission packet](docs/screenshots/echo-v2/optical.png) | [Received emergency](docs/screenshots/echo-v2/terminal.png) · [Recovery summary](docs/screenshots/echo-v2/recovery.png) |

## Host-only activation and rollback

From the repository, with the UNO Q attached over USB, run this single command. It stages the current host code, verifies the staged app, makes a code and service backup, and prompts once for board sudo during activation.

```sh
bash deploy/unoq/stage_v2_adb.sh 1489185379 --activate
```

The staging script reuses the installed pinned Python dependencies when present. For an offline host with missing board dependencies, set `EXO_WHEELHOUSE` to a directory containing the matching ARM64 wheels. Without a wheelhouse, the host can download missing packages during staging. The application itself uses local networking only.

To roll back the latest host activation while retaining persistent mission data, run:

```sh
adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2-backups/latest-host/rollback_host_v2.sh'
```

After activation, read the current address on **System → Connectivity** or **Echo Link → Quick Connect**. No current device URL was established in this session. The deployment path uses the existing service, host-only installer and saved network configuration.
