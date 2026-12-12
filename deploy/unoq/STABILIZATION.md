# UNO Q physical stabilization · 12 December 2026

## Release and incident

The installed release is `/home/arduino/stable-84d05159a40c`. The production working directory and Python entry point are `/home/arduino/survive-x-exo-v2` and `unoq_app.py`. Do not run the old installer or repeat activation on this board. The installed state already matches the new release.

The pre-update handheld.py SHA256 was `3b1c100d2aeec8f417d4aa554a64c62abadf8ffe9e4ee6503ef1e90a07c7dd29`, identical to the older exo_hw_stage/files/handheld.py. That copy lacked the Settings carousel item. The first comparison of common runtime files also found older joystick_calibration.py and unoq_bridge.py. Service path and native renderer sources matched. The older directory offered only a raw .ino.bin. The actual pre-update readback started with a packaged 357416-byte ELF, with SHA256 `edca59cb684ca10881a0d1f5da489a625cbcd4b4d7ce7bebb587b7db5fb2ad08` over that prefix. It did not match the raw file or checked 1.7, 1.8, 2.0, 2.0.1 or 2.1 graphics builds. Its RPC strings included GPS and joystick but no sx_spi3. There is no evidence the raw file was running.

At 14:32:57 UTC the first activation stopped EXO. At 14:32:58.706635 the proxy stopped. At 14:32:58.725614 it started again. The active arduino-router-serial.path watches PathExists=/dev/ttyGS0 and the proxy Requires and Wants the router. EXO has Wants and After only. The router kept PID 1918. The exit trap requested both starts and EXO resumed as PID 8515. No snapshot, SWD invocation, firmware write or host copy occurred in this attempt.

The corrected transaction stops EXO, then the path watcher, serial proxy and router. It checks pending jobs and unit states before SWD. Starting the router first restores the UART and the reverse dependencies. No units are disabled or masked. The router's unit has GPIO reset hooks, so leave it running during normal diagnostics. The second transaction ran the verified readback, loader comparison and application-only recipe, installed the host and restarted services. The production EXO PID immediately after activation was 9880, router PID 9826. Both serial units were active. The first two host connection attempts raced firmware RPC registration. The subsequent handshake returned SX3 version 2, block 960, graphics mode 2 and fragment protocol 2.

## Evidence and recovery

- Arduino Zephyr 1.1.0, FQBN arduino:zephyr:unoq, compiler.cpp.extra_flags=-DEXO_SPI3=2 -DEXO_SPI_BLOCK=960. SPI2 FIFO default enabled. Existing drop-in retained at 2 MHz, 2000 us gap, indexed, adaptive and coordinated. UART RouterBridge retained at 115200 on ttyHS1.
- The only selected build image was `unoq_sketch.ino.elf-zsk.bin`, SHA256 `634b9600221acadd753f281347b8f107ac9fd61f8292caa2aa79f49d85ca5ed9`. The upload script sets filename0 to the pinned loader ELF and filename1 to this image. The recipe verifies the loader, conditionally programs at 0x08100000 and verifies the sketch before continuing. There was no separate post-program dump. Program 376528/786432 B and static RAM 201340/262144 B. The compiler issued a low-memory warning. Remaining 60804 B is not a measured stack margin.
- Host manifest SHA256 `0e14f748eb1ffbbe95b8bd69612c83bd9f5641814166731b374513529605a25e`. Verified 86 paths and 24 in-place assets. No replacement of models, calibration, PINs, pairing, databases or mission data. The isolated GPU tests used the already-installed native library.
- Fresh snapshot `/home/arduino/exo-rollback-stable-84d05159a40c` includes all 85 previous files, list of additions, services, separate state.tgz and the 786432-byte application partition SHA256 `53aae7f851082f78846c30c925274d157da89a4e942f79e2d0a71dc874f9b707`. The manifest passed and an isolated host restore reproduced 85 original hashes. MCU rollback was not exercised. The older `/home/arduino/exo_backup_hw_stabilize/mcu_before_hw_update.bin` remains unchanged at SHA256 `db865a2e2849264409d3c9d7d6cfd03ffa814dce30ca31329f2604b0088fcd16`.

Read-only verification from the Mac

```sh
adb -s 1489185379 shell 'cd ~/survive-x-exo-v2 && sha256sum -c --quiet ../stable-84d05159a40c/files/HOST.sha256 && sha256sum -c --quiet ../stable-84d05159a40c/ASSETS.sha256 && .venv/bin/python -B ../stable-84d05159a40c/verify_stable.py 30'
adb -s 1489185379 shell 'cd ~/exo-rollback-stable-84d05159a40c && sha256sum -c --quiet rollback.sha256 && systemctl list-jobs --no-pager'
```

Only if reverting deliberately, run once from Mac Terminal with stable USB power. This stops services and restores prior application flash and host code, preserving current operator state. The former firmware lacks graphics and the former host lacks the carousel Settings entry. Keep the state archive private. Never overlay it on later mission data automatically.

```sh
adb -s 1489185379 shell -t 'bash /home/arduino/stable-84d05159a40c/activate_stable.sh rollback'
```

For a future release, run `.venv/bin/python deploy/unoq/package_stable.py` on the Mac. Push the newly printed stable directory to /home/arduino/ and run its activate_stable.sh with check before activate. Existing snapshots cause activation to refuse reuse. If any command fails, check the journal, active jobs, hashes and backup contents before another attempt. Never pass a raw binary to OpenOCD.

## Physical checks

1. Unlock normally. From AEGIS move left once to SETTINGS, card 6/6. Turn the encoder to browse. Press it on Home to open the card. Alternatively tap Setup at top right and Full Settings. In menus use the joystick press to select and encoder press to go back. Hold joystick for at least one second to return Home outside protected screens.
2. Open Joystick Cal → Wizard. Release at center, then hold fully Up, Down, Left and Right in order. Hold each position steady for at least one second and press the encoder on Capture Step each time. Release before Apply & Save. If no stable samples are available, wait and repeat the step. Trigger changes sensitivity. Check each direction and release, then verify Repeat. Check Encoder & HW for inversion. Avoid switching off both controls before verifying touch.
3. Touch Cal takes one tap and release per crosshair in the order upper left, upper right, lower right, lower left, center. Wait for the target to move. Select Save only after a good fit. Encoder press cancels during sampling. Recheck corners and center. More → Reset Cal → Touch backup restores the original profile after the first successful save.
4. Encoder & HW must show ID 128, rising valid count and fresh age before compass calibration. Never save a calibration while offline. Keep the unit level away from magnetic interference. Compass Cal → START, rotate slowly through all eight sectors, CONTINUE, point the edge opposite the compass pins north, ALIGN NORTH, hold still for five readings, then SAVE. Advanced offers Flip Y, Swap XY and 5-degree offset steps. Check all four cardinal directions. No tilt compensation is claimed.
5. GPS Diag reports the D0/D1 UART only. Zero bytes means no device data. Check increasing bytes and valid NMEA sentence counts separately from fix status. A phone fix does not certify the UART. Do not rely on stale heading or navigation.
6. Exercise every Home card, Exploration → ATLAS rotation and zoom, then ODYSSEY Training. Switch views with Up/Down during flight, throttle with the encoder, pause/resume with Select and long-press Home. Check for correct touch selection and phantom actions at rest. More → Restart App → Confirm restarts the application. After a planned reboot verify calibration values again.

## Installed pin definitions

The installed 1.1.0 variant, overlay and loader DTS agree. SPI2 uses PB13/14/15 for D13/12/11. CS D10 PB9, DC D9 PB8, reset D8 PB4. Software touch CS D6 PB1, clock D7 PB2, DIN A2 PA6, DO A3 PA7, no IRQ. Joystick A0 PA4, A1 PA5, D4 PA12. Encoder D3 PB0, D5 PA11, D2 PB3. Wire selects I2C2 SDA PB11 and SCL PB10 with pull-ups and open drain. USART3 would overlap but is deferred and unused. Serial1 selects USART1 RX D0 PB7 and TX D1 PB6 at 9600. Internal LPUART1 is the router. INMP441 remains disconnected.

The installed core ignores Wire's stopBit argument. The sketch uses a combined I2C2 write/read and applies bounded open-drain bus clearing with at most nine pulses and a 30-second cooldown. Driver-level bus recovery is disabled and STM32 transfer timeout is 500 ms. The dedicated bus occasionally produces valid QMC readings before errors resume. No evidence isolates a sensor, supply, line or driver fault. The next discriminating physical check is a passive capture of SDA/SCL and module supply during loss, looking for an address NACK versus either line held low. Check the GPS TX signal at D0 for 9600-baud output independently. Do not rewire or reflash on the strength of a stale count.

## Acceptance evidence

- Full Python discovery ran 432 cases, 424 passed locally and eight skipped. All five native cases skipped locally passed on the actual GPU in a disposable runtime copy. Three GeoNames cases still require the full world index. Browser tests passed 3/3. Wokwi checks passed 4/4 including the simulated UART recovery and C++ receiver. Simulation uses a plain wallpaper damage rectangle. The virtual walkthrough rendered 45 captures, including all registered screens. Forced screen entry is not proof of physical reachability.
- Older test fixtures used superseded direct Home entries, vertical carousel gestures, duplicate GPS timestamps or impossible simulated jumps. Updated fixtures exercise the six actual cards, nested routes and encoder traversal. Added a C++ harness for the actual MCU fragment callback plus sensor validity guards. Hardware I2C recovery is not simulated by the callback harness.
- Post-registration journal through the first five minutes showed no repeat missing methods, fragment rejection or traceback. The device showed 14 FULL and 259 DELTA host acknowledgements. A sample of 92 distinct last-transaction observations included 57 retry attempts. Median cost was 13.8 ms per RPC. One 3126-byte transaction took 821.8 ms over 45 calls. Peak MCU full paint was 99.1 ms. Input queue max was 2 ms. Host rolling P95 moved from 684.3 ms to 168.5 ms with mostly delta updates. A mixed-use 200 ms target and physical input-to-photon latency remain unverified.
- QMC ID 128 in phase 3 with valid count 9, age 4 ms and calibrated magnetic heading 287.1 degrees was observed. It reached 27 valid then stalled. A separate 150-second run of 60 samples showed 16 to 33 I2C errors, 3 to 8 recoveries, zero fresh samples, and no serial GPS bytes. Maximum touch polling gap reached 512.5 ms, compatible with the driver timeout but not proof of causation. All 60 diagnostic polls succeeded. Joystick event counter went from 71 to 168 with zero reported joystick or encoder faults. Saved axis swap matched the live MCU. No touch press or release was observed in that interval. These counters do not certify operator intent.
- No real shared graphics presentation was observed during this interval. Capability and native rendering are verified separately from LCD delivery. Physical confirmation of Settings, directional semantics, touch, ATLAS/ODYSSEY presentation and compass rotation remains necessary.

Local run evidence is under `build/stabilize/` in complete.log, native.log, acceptance.json, observations.log, probe.jsonl, ui_walk.json and screenshots/. Keep full logs local.

### Longer observation

After a 314714 ms maximum sample gap, the device recovered without a restart. The QMC reported ID 128, phase 3, valid counts 34 through 744 in consecutive telemetry, including calibrated headings of 287.4°, 335.5°, 356.7° and 230.2°. It then stalled again at 750 with phase 0. This demonstrates changing measurements and stale rejection, with no independent reference for accuracy. Both the saved compass profile and joystick profile remained readable. The live MCU reflected swap and both inversions. Joystick diagnostics later reported two faults and two recoveries. The encoder reported zero faults. Mixed frame P95 reached 883.7 ms, so the responsiveness target failed. See epochs.json for the time series at approximately two-second intervals.

The corrected service order was exercised on the UNO Q. A separate mock systemd regression verifies that cancellation or a competing start blocks SWD access and restores the service chain. It does not flash any device.
