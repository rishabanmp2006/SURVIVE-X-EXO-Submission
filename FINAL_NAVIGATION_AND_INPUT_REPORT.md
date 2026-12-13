# EXO V2 handheld navigation and input

## Why the display showed grey boxes

The initial physical frame painted one solid grey for each of 8 × 4 samples across the 288 × 144 map. The simulator immediately showed the finer 3-pixel sampling. The source was a genuine 2048 × 1024 NASA lunar albedo image, reduced to a local 1024 × 512 greyscale grid. Each tile sampled a single location, quantized the shade, and sent a filled region through the RGB565 drawing protocol. RGB565 preserved those flat regions. The earlier renderer needed 16–18 acknowledged frames for a refined view, and changing the view could restart refinement. The earlier release measured 172–186 ms of host encoding alone per refined view. This explains the appearance reported by the user and the code path. The available evidence points to sampling and transfer scheduling. It gives no indication of missing imagery, a tile cache fault, or a projection error causing rectangular cells.

## Handheld changes

The default map uses a north-up spherical azimuthal equidistant projection. Its rings measure real surface distance from the map center. Position, target, base, saved waypoints and geographically selected USGS landmarks share the same coordinate transform. Landmark coordinates represent feature centers. Available local imagery describes albedo and does not provide elevation contours or surveyed crater outlines. The dashboard retains its NASA basemap.

Search, Compass and To base are on the main screen. Select the map to pan with directional input, select again to exit, and use +/− to zoom. Options contains position and waypoint actions. Selecting a target opens guidance with distance, initial bearing, source, and the original compass-style arrow. A change in bearing animates over the shorter angular interval. The arrow shows an absolute north-up bearing. The device has no established lunar heading reference. The separate Earth compass remains available. Stop guidance clears the active target. A straight connection conveys direction only, with terrain clearance unknown.

| Previous physical first-pass reconstruction | Tactical map | Target guidance |
|---|---|---|
| ![Previous coarse map](docs/screenshots/nav-input/before.png) | ![Tactical map](docs/screenshots/nav-input/map.png) | ![Guidance](docs/screenshots/nav-input/guidance.png) |

All three captures are native 320 × 240 host images. The first reproduces the old MCU sampling interval. The other two use a simulated south-polar position and Shackleton as destination. Physical-panel photographs remain outstanding.

## Rotary and rendering audit

The current and original sketches sample encoder CLK falling edges and use DT to assign direction. They impose a 25 ms minimum interval and can enter a noise cooldown after more than six edges in 60 ms. The encoder push produces Back and the joystick push produces Select. RPC direction records contain a sequence, session and frame ID but no sensor identity or independent detent counter. These firmware rules may limit fast rotation. No physical trace identifies a firmware defect warranting a flash.

The Linux consumer previously discarded healthy direction events above six per 250 ms, including distinct detents dequeued in a burst. The new consumer retains sequence duplicate protection, applies burst suppression only during peripheral faults, rejects obsolete session, frame context and over-age input, and wakes the UI loop on action arrival. Menu highlights, System entry focus and Knowledge submenu routing were corrected. Documents scroll one line per action to their rendered bounds. No automatic acceleration is applied.

The carousel updates selection immediately and decays the active transition using elapsed time. If the ordinary dirty-region encoder cannot isolate a home change, it can replay the carousel band from cached wallpaper when all outside primitives match. The map caches visible landmark candidates and sends a single complete geometry frame on entry. Focus changes use the existing acknowledged delta protocol.

## Measurements on UNO Q 1489185379

The final staged Python build ran 40 events per screen, repeatedly reversing direction, with isolated temporary application data. Timings below are milliseconds, median / p95. The encoder timing includes its own render. Each screen produced one full transaction followed by 39 deltas. The test acknowledged frames in software and exercised the production callback and dispatcher with generated RPC records.

| Screen | Render | Render + protocol encode | RPC callback through dispatch |
|---|---:|---:|---:|
| Home carousel | 0.82 / 1.55 | 6.21 / 8.00 | 0.27 / 0.33 |
| Mission AI | 1.06 / 1.25 | 1.55 / 2.38 | 0.24 / 0.30 |
| Knowledge AI | 3.52 / 3.81 | 4.22 / 4.43 | 0.27 / 0.29 |
| Tactical map | 4.00 / 4.12 | 4.85 / 5.27 | 0.27 / 0.35 |
| Resource Guard | 3.17 / 3.45 | 3.84 / 4.04 | 0.26 / 0.34 |
| Echo Link | 0.47 / 0.64 | 1.24 / 1.43 | 0.22 / 0.27 |
| System | 0.48 / 0.67 | 0.98 / 1.11 | 0.22 / 0.34 |

The tight render/encode benchmark used 1.578 CPU seconds over 1.598 seconds and peaked at 51.49 MiB process RSS. A staged run before the final focus and carousel adjustments exercised actual Knowledge retrieval and LFM generation, a local authorized HTTP session, an inbound Echo message, and map rendering. Retrieval plus submission took 18.33 ms. Time to first token was 37.37 s. Across 950 active-generation samples, dispatch + tick + map draw took 8.81 / 15.11 ms. The UI process averaged 10.29% CPU and peaked at 59.99 MiB, excluding the separate inference process. The service memory limit read 2,147,483,648 bytes.

Existing production telemetry showed a mixed-screen frame acknowledgement median / p95 of 1,141 / 2,089 ms and peak MCU paint of 466 ms, with maximum host input queue delay of 11 ms. A later service window registered 148 / 1,067 ms and peak paint of 461 ms. The transfer path can dominate what the user sees. Neither window measures detent-to-pixel latency on the final release. Hardware duplicate, missed and reversed detent counts require an independent record of physical turns.

## Regression and physical acceptance

The full Mac suite ran 331 tests, 328 passed and three were skipped. Six focused map and input tests passed on the board. Board Python emitted an unclosed SQLite connection ResourceWarning during that run. Coverage includes carousel and screen entry, ordinary focus wrap, rapid reversal, repeated sequence rejection, stale screen/session suppression, document bounds, touch and keyboard, Quick Settings, confirmations, projection at the pole and longitude seam, target bearing and single-transaction map rendering. Physical switches, touch accuracy and panel presentation require this short operator test:

1. On Home, move ten deliberate detents each way. Count each focus change, check both directions and confirm the original selection. Reverse rapidly, stop, then select. Watch for trailing movement, double steps and wrong launches.
2. In Mission and Knowledge, scroll a document to both ends. Open Quick Settings, a keyboard and a confirmation. Use joystick Select, encoder Back and touch. Verify each press triggers its displayed action once.
3. Enter Navigation, pan, zoom, search for Shackleton and select it. Check that landmarks appear on the first complete frame, guidance updates after changing the supplied position, and Stop returns to the map. Check Resource Guard, Echo Link and System focus after leaving navigation.
4. Repeat a rapid reversal during inference while a paired client sends Echo. Film the knob and screen together if measuring detent-to-visible latency. Count missed, extra and incorrect-direction moves separately and record frame rate. This is the outstanding end-to-end acceptance.

## Host deployment

The staged host release is on the board. The board requires an interactive sudo password for activation. From the USB-connected computer:

```sh
adb -s 1489185379 shell -t 'sudo bash /home/arduino/exo-v2-stage.gYRvK0/deploy/unoq/activate_host_v2.sh'
```

The activation script backs up the live host files, installs with --skip-firmware and checks local HTTP health. This work changes host software only. The sketch, wiring, network profiles, model, user data, PIN and calibration were outside the deployment changes.

At the final device check, the live map checksum still matched the prior release. The active service served the dashboard root with HTTP 200 at http://10.172.110.68:8765/ on the board's wlan0 address. From the Mac at 10.172.110.34, the direct Wi-Fi request reported “No route to host” despite a neighbor entry and a board listener on 0.0.0.0:8765. The available observations establish board-local access. They do not distinguish hotspot isolation from client routing or local network policy. A second client reaching the dashboard over the hotspot remains unverified.
