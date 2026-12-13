# Final handheld UX and lunar map

The six carousel applications retain their existing identities. Navigation now opens on a georeferenced lunar surface map. Echo Link opens on Messages, Connect and Emergency, with local Mission Control availability and the number of pending reports above them.

## What changed

| Application | Previous first screen | Current first screen |
|---|---|---|
| Lunar Navigation | Position, target and base text plus separate Find, Plot, waypoint and Earth navigation controls. Plot contained axes and markers on a blank background. | Pannable surface imagery, markers, named landmarks, zoom, search, waypoints, Earth compass and return to base. Position entry and Earth navigation are under Settings. |
| Echo Link | Seven entries including separate monitoring, recovery and optical workflows. | Three actions. Messages groups incoming and outgoing traffic by peer. Connect groups invitations and optical transfer. Recovery continues automatically. Communication history is under System → Black Box → Echo history. |
| Mission AI | Five entries, a progress summary and a second Home action. | Ask Mission AI, Emergency Procedures, Mission Tasks and Documents. Task progress is visible inside Tasks, with a link to the full progress view. |
| Knowledge AI | Chat opened with three suggested questions competing with the composer. | Direct chat with question entry, history, new conversation and sources. Options holds the suggested prompts and answer length. Stop remains visible during local generation. |
| Resource Guard | Three gauges and overall estimated endurance. | The gauge-first layout remains. Both the gauge and its label open the resource. Details show reading history, warning and critical thresholds, and manual/simulated update controls. |
| System | Sensor telemetry and nine action buttons on entry. | Connectivity, Device and AI, Black Box, Settings and Power. Calibration and PIN controls are secondary. Quick Settings still opens Contingency Mode. |
| Browser | Coordinate plot and navigation form, expanded composer and communication timeline. | Geographic map on the mobile dashboard, secondary coordinate form, and a communication terminal with a compact composer and expandable history. Mission Builder and administrative access remain available through the dashboard. |

## Imagery and plotting

The original handheld plot had no image layer. The new map uses the 2019, 2,048 × 1,024 TIFF downloaded from NASA SVS. Its SHA-256 is `13b797422e8c4b8607ff2b2623ac3a046a6da0132d567c2d272d92fad7052c4a`. It matches the pre-existing raw source archive byte for byte. Credit goes to NASA’s Scientific Visualization Studio, Ernie Wright, the LROC team at Arizona State University, and the LRO/LOLA team. SVS identifies its visualizations as public domain unless otherwise marked. The product page identifies these credits and gives no separate restriction on the map. [NASA SVS CGI Moon Kit](https://svs.gsfc.nasa.gov/4720/) · [Source TIFF](https://svs.gsfc.nasa.gov/vis/a000000/a004700/a004720/lroc_color_poles_2k.tif) · [SVS usage policy](https://svs.gsfc.nasa.gov/help/)

The image spans both poles and all longitudes. LROC WAC provides the color imagery from 70°N to 70°S. NASA fills the polar regions with lower-resolution laser albedo from LOLA and inpaints small high-latitude gaps. LUNA-01 near the south pole therefore shows lower-resolution albedo. Zoom enlarges the available measurements. No independent high-resolution regional mosaic is bundled. This product supports geographic orientation, with no terrain-clearance or hazard validation. [NASA dataset and coverage](https://svs.gsfc.nasa.gov/4720/)

The map uses a simple cylindrical longitude/latitude grid with north at the top. For width W and height H, horizontal pixel-edge position is W × (east longitude + 180) / 360. Vertical position is H × (90 − latitude) / 180. The central meridian is 0°. Pixel centers are sampled within those bounds. The viewport wraps signed longitude, takes the shortest longitudinal difference when plotting markers and clamps its latitude so it cannot pan beyond either pole. At the pole all longitudes identify the same physical point; a cylindrical map stretches distances horizontally at high latitudes. The coverage grid is independent of the existing spherical distance and bearing calculation.

Named features come from the existing USGS/IAU database. The viewport selects prominent visible features by recorded diameter and avoids overlapping labels. Tests check named Shackleton at 89.67°S, 129.78°E, both poles, the prime meridian, the antimeridian and projection round trips. Mission waypoints, the supplied lunar position, the target and base use the existing mission coordinate convention. [Database provenance](data/lunar/ingestion_report.json)

## Handheld controls

- **Map** — drag the image to pan. Use **+** or **−** to zoom between 1× and 16×. With hardware controls, move focus onto the map and press Select, use the joystick directions to pan, then press Select or Back to exit pan mode. Encoder navigation can focus the on-screen controls. Selecting a named landmark or a waypoint sets the target and opens its region at 8×.
- **Guidance** — P marks supplied position, T the target and B the base. The strip below the image gives the position source, target, direct distance and bearing when known. **To base** selects the mission base. **Compass** opens the original animated Earth compass; Back returns to the lunar map.
- **Map settings** — enter a manual or simulated lunar position, save the target as a waypoint, set it as base, or enter the existing Earth navigation tools. Pan and zoom change the view only.
- **Messages** — select Control or Crew, then **Write** or **Attach**. Attach offers a mission status packet, an existing recovery summary when available, and the current incident when active. Read a received report from its message card. The receiver acknowledges it explicitly. A manually attached recovery references the original snapshot; the automatically generated recovery keeps its existing delivery ID.
- **Connect** — open the displayed local terminal URL or invite Control or Crew via a short-lived, single-use QR. **Offline data QR** opens a report preview and requires confirmation before showing its contents. Printing or scanning the optical packet does not acknowledge a message.
- **Emergency** — choose the incident category, inspect the captured mission state and confirm. An unavailable receiver leaves the report queued. Its receipt changes only after receiver acknowledgement.

## Storage and performance

The handheld uses a 1,024 × 512 grayscale raster, memory-mapped read-only (524,288 bytes). The browser uses a 2,048 × 1,024 JPEG (441,254 bytes). Together the shipped assets occupy 965,542 bytes. The handheld has no runtime image codec dependency. Five sampled scanline representations and eight landmark selections can be cached. The 288 × 144 map panel resolves to 96 × 48 albedo samples on the existing TFT transport. Labels and controls render separately at native resolution.

The host first encodes a coarse map and the interactive controls, then sends finer bands through the existing acknowledged Profile 3 delta protocol. A changed viewport or missing baseline starts a new coarse frame. Firmware, the exclusive LFM worker and the 2 GiB systemd limit remain intact.

| Staged UNO Q measurement | Result |
|---|---|
| First map frame, global / 2× / 4× | 20.29 / 15.12 / 12.27 ms |
| Total host encoding for each refined view | 172 / 186 / 172 ms |
| Frames including initial preview | 16 / 18 / 17 |
| Peak RSS of isolated application benchmark | 55.22 MiB |
| Active service limit | 2,147,483,648 bytes |

These numbers measure host-side encoding on the actual board, using software acknowledgements. Physical RPC transfer and TFT repaint time are additional. User-perceived pan latency, touch accuracy, encoder feel and sunlit-screen readability require hands-on acceptance.

## Verification

- **Mac regression suite** — 328 tests ran, 325 passed and three optional GeoNames tests skipped. Existing interaction tests now traverse the changed visible menu paths and retain their underlying assertions. New tests cover projection, longitude wrap, poles, named coordinates, zoom, pan, bounded refinement, search/waypoint target selection, Earth-compass return and the three Echo entry actions.
- **Actual UNO Q, isolated host release** — 21 focused tests ran against disposable data. Twenty passed and the macOS-only optical decoder test skipped. The tests exercised the map, mission systems, authenticated clients, recovery, queueing, receiver acknowledgements, QR generation and AI exclusivity. Native optical QR decoding ran on the Mac.
- **Phone-sized browsers** — two independent Chromium sessions at 390 × 844 exercised a genuine Control disconnect, queued emergency, recovery report, explicit acknowledgement and retained authorization. A separately paired administrative session loaded the 2,048-pixel offline mosaic. The dashboard and terminal fit the phone viewport without horizontal overflow.
- **Persistence** — the board produced a consistent SQLite backup through a read-only connection to its live mission-systems database. Staged initialization on the copy preserved the contents of all 11 pre-existing tables. A separate disposable-board run created and queued a structured status attachment through handheld handlers.
- **Running service** — the installed service answered its health check on the board at `http://10.172.110.68:8765`. The new release passed staged import and asset checks. Staged measurements do not establish that the new interface is installed or displayed on the physical unit.

## Native screenshots

All six primary screens were rendered and visually inspected at 320 × 240. The screenshots use disposable mission state. The resource readings and lunar position in these examples are labeled simulated.

| Mission | Operations | Device |
|---|---|---|
| [Mission AI](docs/screenshots/final-ux/mission_ai.png) | [Lunar map](docs/screenshots/final-ux/lunar_nav.png) | [Echo Link](docs/screenshots/final-ux/echo_link.png) |
| [Knowledge AI](docs/screenshots/final-ux/assistant_info.png) | [Resource Guard](docs/screenshots/final-ux/resource_guard.png) | [System](docs/screenshots/final-ux/status.png) |

## Activation and rollback

The staged host release on UNO Q serial 1489185379 is ready. Noninteractive activation returned `sudo: a password is required`. Run the following command from a terminal with the board attached. The installer backs up the previous host code and unit and checks service health after activation.

```sh
adb -s 1489185379 shell -t 'sudo bash /home/arduino/exo-v2-stage.U9pw52/deploy/unoq/activate_host_v2.sh'
```

To restore the latest pre-activation host backup:

```sh
adb -s 1489185379 shell -t 'sudo bash /home/arduino/survive-x-exo-v2-backups/latest-host/rollback_host_v2.sh'
```

The physical acceptance pass should open Navigation from the carousel, let the image refine, drag and zoom near the pole, return from Earth Compass, then use two authorized phones to receive and acknowledge a report. Use the URL shown by the handheld if the hotspot later assigns a different address.
