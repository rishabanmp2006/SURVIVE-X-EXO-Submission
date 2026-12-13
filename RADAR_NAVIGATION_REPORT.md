# EXO V2 proximity radar

The handheld and Mission Control open the same north-up radar. Search, Set base and Return are the primary controls. Earth is the physical operating environment. The optional Bengaluru demo must be chosen explicitly on the board. A target on another body never changes the observer’s position or celestial body.

## Native handheld output

| Bengaluru demo with Minto Eye Hospital selected | Shackleton selected from Earth |
|---|---|
| ![Native radar](docs/screenshots/nav-input/proximity-radar.png) | ![Cross-body details](docs/screenshots/nav-input/shackleton-details.png) |

These 320 × 240 captures use the host display adapter and explicitly simulated position and heading. The green center symbol shows orientation when validated heading is available. Muted dots represent nearby places, amber marks the destination, and blue marks the base. The destination can share a coordinate with another marker. The larger blue ring remains visible around a coincident destination.

## Actual sensor and board status

USB ADB identified UNO Q 1489185379. The running service supplied no serial GNSS port, no USB serial receiver appeared under the ACM, USB or serial-by-id paths, and the wireless GNSS listener on port 8888 had no established peer. A live GPS fix and physical walking movement could not be verified. The MCU reported 11,788 valid magnetometer samples, 11,785 emits, a 28 ms latest sample age and zero reported sensor errors at one inspection. Its service used the existing bench calibration and a −1.07° declination. These observations establish a working sample stream. Absolute pointing accuracy still needs a physical reference.

The radar consumes the existing NavigationState validity checks for fix, age, coordinates and accuracy. It displays the accepted sensor source and can retain the last observed live fix with age during a signal loss. An explicit manual or simulated position takes precedence until Use sensors is selected. A neutral center mark represents missing heading. True, magnetic and simulator heading references are labeled separately. The change adds no phone-location service.

## Data and search behavior

The existing regional database contains 3,553 OpenStreetMap points in 2,465,792 bytes. Its recorded Bengaluru–Bannerghatta bounds are 12.70–13.05° N, 77.45–77.75° E. Coverage comprises 1,033 hospitals, 918 clinics, 130 police locations, 1,025 settlements, 291 shelters and 156 water sources. Some mapped medical facilities include colleges. Schools, pharmacies, fuel stations and transport stops have no dedicated category in this extract. Coverage outside its bounds is limited. The optional world index was absent on this UNO Q. Attribution is © OpenStreetMap contributors, ODbL 1.0. [Regional extraction record](docs/reports/STAGE4.md)

The 5,488,640-byte bundled lunar database contains 9,087 named features and 28 landing sites. The local catalogs supply names, categories, source and coordinates. Search works offline. A nearby same-body search result becomes the destination immediately. A tapped dot opens its information panel with destination and base actions. Overlapping touch areas offer a list. Distant same-body results show surface distance, and cross-body results show the mean 384,400 km Earth–Moon separation. This mean describes body separation, independent of current observer and feature. No cross-body surface bearing is computed. Existing legacy mission waypoints retain their lunar interpretation.

## Projection, movement and controls

Radial distance is spherical great-circle distance on the observer’s body. A marker's east and north offsets are proportional to the sine and cosine of its initial bearing. The outer circle is the selected range, with inner rings at one-third and two-thirds. Ranges span 100, 250, 500, 1,000, 2,000 and 5,000 m. An amber edge cue points toward an off-scope local destination. The default local guidance limit is 25 km, configurable to 5 or 50 km in Options. An Earth–Moon search never produces that cue.

The display interpolates accepted successive positions for up to 650 ms using the short longitude interval. Displacements below the larger of 3 m and half reported accuracy are held. The display settles at the latest accepted location. Cached spatial-cell candidates are filtered and ranked against the display origin and at most twelve nearby dots are shown. Static ring geometry and repeated projections are cached. The existing acknowledged display protocol restores changed regions and can replay the scope independently of surrounding controls. Rotary up/down adjusts range on the main radar. Left/right moves focus, Select opens a control, and the List button offers an alternative to a dot's 23 × 23 pixel hitbox.

Range, supplied position and local-guidance settings are saved per mission in the existing SQLite store. Base and target use the existing mission records with added body and source metadata. Both clients use the same radar service. Existing untagged lunar records and the legacy mission API remain readable. The host build keeps existing firmware, calibration, networking, PIN, model and 2 GiB systemd limit.

## Verification

- Full local regression suite ran 335 tests. 332 passed and three were skipped. Ten focused navigation, input and authenticated dashboard tests passed on the UNO Q. Board Python reported SQLite resource warnings during testing. The lunar search connection now closes explicitly.
- Native tests cover geodesic/ring scaling, stationary jitter, interpolation and stale fixes, marker hitboxes, base/return, persisted target, range controls, centered plotting, nearby and distant terrestrial results, and lunar results from Earth and a simulated lunar position. The existing carousel and non-navigation suites also ran.
- A real Chromium browser paired with an isolated instance of the staged UNO Q service over USB forwarding. It opened the radar, selected Minto Eye Hospital, checked the shared destination HUD, searched Shackleton, and verified that the lunar result had no local destination action. No external requests occurred in that browser run.
- On the staged board, 40 generated range inputs produced 28 changed frames (one full and 27 deltas). Frame acknowledgements in this benchmark were synthetic. Radar render median/p95 was 6.70/27.38 ms. Render plus protocol encoding was 13.92/16.49 ms. Direction callback through dispatch measured 5.21/5.73 ms. Measurements sample different passes, including cached passes.
- During actual local LFM generation, 974 samples of a generated input plus tick and radar render measured 13.40/22.38 ms median/p95. Knowledge retrieval and submission took 18.54 ms. Time to first token was 35.66 s. UI CPU averaged 15.25% of one core and peaked at 60.19 MiB process RSS, excluding the separate inference process. An authorized Echo client sent a message during this run.
- The previously running service reported mixed-screen acknowledgement p95 of 1,295 ms and peak MCU draw of 464 ms. These historical values and the staged Linux timing do not measure the new radar's physical input-to-photon latency.

## Deployment and physical acceptance

From the attached host, use the staged host-only activation command:

```sh
adb -s 1489185379 shell -t 'sudo bash /home/arduino/exo-v2-stage.ZokkPG/deploy/unoq/activate_host_v2.sh'
```

After activation, open Navigation and check the sensor status. Select Options → Bengaluru demo to try a known local scene indoors. Search for Minto Eye Hospital, set a base, rotate through the ranges, and select Return. Search Shackleton and verify its details screen. For physical acceptance, connect a supported GNSS source, choose Use sensors, walk with a clear fix, then stand still. Check center stability, marker motion, loss-of-fix age, compass alignment and touch selection on the TFT. Physical walking accuracy, panel smoothness and touch-to-photon timing remain unmeasured.
