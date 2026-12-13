# Stage 05 · Mission Control

**SURVIVE-X: EXO V2 · Team SyMbioTe · 6 December 2026**

**PASS** for software integration and isolated UNO Q execution. **PENDING** for installed-service activation and Stage 06 physical acceptance.

## Delivered

- Nine responsive Lunar Amber views served from local assets by FastAPI in the same process as the handheld. The dashboard reuses the EXO V1 offline lunar imagery and the V2 mission guard, scoped retrieval, existing inference worker and handheld assets. The running application shares its stores across both interfaces.
- Mission Builder supports drafts, edited versions, reviewed activation, phases, checklist tasks and prerequisites, ordered procedures, source documents, a mission base, waypoints and resource configuration. PDF and UTF-8 TXT extraction produces locally indexed evidence. Portable JSON carries the mission and extracted source sections. LUNA-01 is included and available for selection.
- Authorize a browser once from System → Connectivity. Each browser has a persistent, revocable device identity and separate conversation history. Crew and Mission Control are selectable Echo Link endpoints. Both AI modes share one model worker. Mission procedure lookup and checklist access remain available during generation.
- Navigation, Resource Guard, Echo Link, Black Box and System use live application data. Lunar positions and resources display their supplied source. System reports host RAM, storage, CPU thermal-zone readings, worker configuration and available Earth sensors.

## Verification

| Check | Result | Evidence |
| --- | --- | --- |
| Python suite and asset checks | PASS | 316 passed and 3 skipped out of 319. The skips require the optional GeoNames world snapshot. SQLite and release assets verified on the workstation and staged UNO Q. |
| Mission Builder | PASS | Created, edited, previewed and activated a mission. Rejected stale review versions and invalid PDF/TXT uploads. Indexed text extracted from both formats. Verified deterministic procedure wording and source IDs, and checked task progress after restart. |
| Pairing and authorization | PASS | Independent browser identities, pairing expiry and attempt limits, Control/Crew permissions, request validation, persistent cookies and revocation tested. |
| Echo Link | PASS | Two independent HTTP sessions. Control went offline while Crew sent three IDs twice. Restart preserved three queued messages. Control received and acknowledged all three, and Crew saw three receipts with no duplicates. Chromium also acknowledged an incident from the rendered inbox. |
| Chromium and legacy browser regressions | PASS | Verified browser pairing, responsive layout, offline-local assets, displayed receipt acknowledgement, procedure preview and deterministic Mission AI. The browser made no remote requests. |
| Real inference on UNO Q | PASS | A temporary runtime tested two paired HTTP sessions using the installed LFM2.5-1.2B-Instruct Q4_K_M model. Knowledge AI returned 65 tokens with 23 nonempty stream updates and two NASA source IDs. First token at 43.29 s, 3.65 tokens/s, 60.84 s total. Mission AI Quick returned 16 tokens in 35.21 s, reached first token at 31.06 s, and streamed six nonempty updates with mission-scoped references. A competing generation was rejected while deterministic Mission AI remained available. The same-worker cancellation and client isolation paths passed host integration tests. |
| UNO Q resource usage | PASS for measured run | Model peaked at 772,376 KiB RSS (about 754 MiB). The board reported 3.58 GiB total RAM and 14.34 GiB free on the app partition. CPU zones measured 40.5–41.2 °C before and 50.6–50.9 °C after. Four virtual handheld renders took 16.62 ms together during inference. |
| Host-only rollback | PASS in fixture · PENDING on board | Backup, overlay and restore preserved runtime state and removed newly added code in the rollback test. The board accepted service-unit syntax and staged imports. Privileged service switching requires the operator command below. |
| Physical controls under load | PENDING | The installed older service reported 609 ms p95 frame presentation and 463 ms maximum MCU render in a sampled baseline interval. The new isolated render test does not measure TFT presentation or touch latency. Recheck physical responsiveness, splash and carousel motion after activation. |

## Existing mobile hotspot and browser access

The normal workflow uses the saved mobile hotspot connection. Runtime discovery reads the active Wi-Fi interface and its IPv4 address. It leaves the saved profile and automatic reconnection in place. The optional UNO Q hotspot is available from a separate fallback menu.

1. Join the same mobile hotspot as EXO. On the handheld, open **System → Connectivity** and scan **Dashboard QR**, or enter the displayed address.
2. A new browser needs one authorization code from **Authorize browser**. Choose **Crew** or **Mission Control** in **Echo Link**. A previously authorized browser reuses its session on that address. The optional **Management code** grants mission editing and settings access without tying those permissions to an Echo Link endpoint.
3. If the device advertises its existing local hostname, open **System → Use stable address** in the paired dashboard to move the session to that hostname. This keeps the browser origin consistent through IPv4 changes. A browser using only an old numeric address may need to authorize once at the new address if the old address is already unreachable.

| Connectivity check | Result | Observed |
| --- | --- | --- |
| UNO Q Wi-Fi and dashboard | PASS | `wlan0` on the saved profile, automatic reconnection enabled. The UNO Q dashboard returned HTTP 200 at [http://10.172.110.68:8765](http://10.172.110.68:8765). The Mac resolved `symbiote.local` to that IPv4 address. |
| Hotspot client traffic from UNO Q to Mac | PASS | The UNO Q reached the Mac at `10.172.110.34` via both ICMP and direct HTTP over `wlan0`. |
| Mac-initiated access to UNO Q | FAIL in the test environment | Direct HTTP and Chromium reported the address unreachable, although the Mac reached the hotspot gateway and the UNO Q could reach the Mac. The evidence rules out complete peer isolation. It does not establish why Mac-initiated traffic failed. |
| Offline Echo Link and QR | PASS | Two isolated Chromium browsers exercised the staged app on the UNO Q over a temporary USB tunnel, with no remote requests. Verified offline queueing, retry, explicit receipts, endpoint selection and authorization after reload. A separate test exercised native handheld Echo Link handlers and both HTTP clients on the board through a restart. Apple Vision decoded the dashboard URL from the [native QR frame](docs/screenshots/stage05/connectivity-qr.png). |
| Physical handheld plus two hotspot browsers | PENDING | Complete after activating the updated host service. Use the phone or two other hotspot clients to confirm direct browser reachability and operate the TFT. |

## Activation and rollback

The final release passed staged preflight on USB serial `1489185379`. The existing service remains active until the operator enters the UNO Q sudo password. Activate the staged host code with one prompt.

```bash
adb -s 1489185379 shell -t 'sudo bash /home/arduino/exo-v2-stage.fi1yPg/deploy/unoq/activate_host_v2.sh'
```

Activation uses `--skip-firmware` and checks the local HTTP health endpoint. It backs up the previous code and unit before replacing them. To restore the prior release, use the recorded host backup.

```bash
adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2-backups/latest-host/rollback_host_v2.sh'
```

After activation, verify `systemctl show exo-v2 -p MemoryMax -p MemorySwapMax` reports `2147483648` and `0`. This is a service-wide OS limit. The worker's RSS check supplies additional monitoring. Complete the [Stage 04 physical checks](STAGE_04_MISSION_SYSTEMS_REPORT.md), the direct two-browser run on the existing mobile hotspot and physical input tests during streaming before Stage 06 sign-off.

## Dashboard captures

[Desktop overview](docs/screenshots/stage05/mission-overview.png) · [Lunar navigation](docs/screenshots/stage05/navigation.png) · [Mobile Resource Guard](docs/screenshots/stage05/resource-guard-mobile.png)
