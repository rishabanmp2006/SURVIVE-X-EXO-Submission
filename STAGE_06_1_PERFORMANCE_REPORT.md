# Stage 06.1 performance and polish

## Carousel and handheld rendering

The host positioned the large title, subtitle, icon and Open button using different rules. The title could reach its own horizontal clamp while the icon continued sliding. The subtitle was measured before fitting the string for display. These differences disappear at rest, which explains why an end-frame check missed them. The MCU accepts an absolute x coordinate and uses the same x when painting each 16-row band.

The renderer now fits each label first, measures the emitted glyphs, and computes one center constrained by the widest item. The icon, both labels, capsule and Open text share that center. The card outline, hitboxes, input behavior and 160 ms easing are unchanged. A focused test interrupts a transition at 41 ms and samples eight times through 210 ms. It checks all text centers against the actual icon call and replays encoded delta packets against a full RGB565 reference. This exercises the production TFT protocol with a software rasterizer. A visual check of the staged build on the physical panel remains outstanding.

The Knowledge and Mission chat screens distinguish model startup, pre-token preparation and streaming using worker state and received content. Stop remains available through all three phases. Retrieval completes synchronously before submission. The screen does not display a made-up retrieval animation. The Knowledge landing screen caches its offline corpus summary by file revision. Home invalidation now tracks the visible compass badge instead of every raw heading value. The main loop reuses its validated GPS snapshot when looking for the session's first fix. The accepted radar geometry, controls and firmware were left intact.

## Inference on UNO Q 1489185379

The board has four Qualcomm Kryo-V2 cores in one cluster, one hardware thread per core, with a 2.016 GHz maximum. The installed aarch64 llama.cpp build is 12110 (cd959bae9), built with GNU 14.2. The server loaded libggml-cpu. CPU flags include ASIMD. Its device listing advertised no offload device. The configurations below use one slot, context 1024, prompt caching, and the existing LFM2.5-1.2B-Instruct Q4_K_M weights. No inference server rebuild, affinity restriction, passage reduction or model preload was used.

**Selected configuration:** four generation threads, four prompt-evaluation threads, batch 64 and microbatch 32. In the following paired runs each process started cold, then reused its server. The already-running handheld service remained active. The staged test instance alternated Home and radar, generated directional inputs and drew frames. Each cell shows three-thread baseline → four-thread candidate. Server total starts at submission; retrieval precedes submission. Times include sampled, variable-length real answers.

| Question | Prompt eval, s | First token, s | Decode, s | Tokens/s | Server total, s |
|---|---:|---:|---:|---:|---:|
| Regolith dust, cold | 38.86 → 31.87 | 43.49 → 34.14 | 17.74 → 19.34 | 3.61 → 3.88 | 61.24 → 53.48 |
| SXP-01 readiness, warm | 30.05 → 24.65 | 30.08 → 24.68 | 9.22 → 9.14 | 3.80 → 3.83 | 39.30 → 33.82 |
| Habitat CO₂ limits, warm | 39.58 → 32.38 | 39.60 → 32.41 | 13.47 → 17.58 | 3.64 → 3.87 | 53.08 → 49.99 |
| Same CO₂ question repeated | 0.85 → 0.71 | 0.88 → 0.72 | 14.13 → 18.75 | 3.61 → 3.84 | 15.01 → 19.48 |

The bottleneck was evaluating 163–213 prompt tokens. Across the four-thread cases retrieval took 7.2–41.1 ms, message assembly 0.014–0.074 ms, applying the template 6.9–14.4 ms, and tokenization 3.8–9.0 ms. Cold server startup was 4.61 s in the first baseline run and 2.23 s in the subsequent candidate run; the OS file cache was not purged. Subsequent requests reused a ready server. Repeating the full prompt reused 209 tokens. The 5–10 s target was not reached on fresh questions. Changing the host configuration saved roughly 5–9 s to first token on these prompts. Longer sampled answers explain why faster decoding can still increase decode wall time.

A third comparison used three decode threads, four evaluation threads and 128/64 batching. TTFT was 33.59 s for dust and 24.39 s for mission readiness, close to 34.14/24.68 s at four threads. Its decode rates were lower at 3.59/3.69 tokens/s. The larger batch provided little advantage on this set. Peak model RSS was about 764 MiB in both complete comparisons. The warmest thermal sensor at the end of the three- and four-thread series read 54.1°C and 59.4°C respectively. The series ran sequentially; these readings include retained heat. The active service and its cgroup both reported a 2,147,483,648-byte limit. The isolated benchmark was outside that service cgroup.

**Answer quality.** Both configurations grounded the dust response in finer particle sizes, EVA duration and cleaning method. Both mission answers named the unit, tripod, calibration plate and terminal. Both declined to supply a numeric current habitat CO₂ limit absent from the excerpt. Some model responses included a literal “[doc_id]” alongside the actual source identifier, and the model varied in verbosity. Both configurations abstained on the lottery question before starting inference and returned the same three approved simulated emergency steps and citations. No evidence text, critical instructions or output budget was shortened to improve timing.

## Startup, idle and restart

- The active service took 0.32 s from systemd “starting” to “started” on this boot and another 4.06 s to its first UI metric. The log showed early bridge retries while the MCU method was becoming available. These timestamps do not establish the first visible physical frame.
- On the board the staged harness imported in 0.40–1.03 s and initialized in 0.17–0.18 s. In a paired installed/staged test, the first splash draw took 2.34/2.27 ms and splash-to-PIN took 1.81/1.82 s. Initialization fits inside the existing splash interval. The model starts on demand.
- The same 200-iteration Home test changed simulated heading while sensor availability remained constant. The installed build invalidated Home 200 times, the staged build three times. Host CPU in this harness fell from 10.53% to 4.26% of one core. The last installed-service sample showed 15.8% process CPU and 57.9 MiB RSS under a different workload.
- Six alternating Mission/Knowledge entry, submit, cancel and exit cycles rejected concurrent submissions. Stop plus release took 74–263 ms in these early cancellation tests. Host RSS settled at 32.09 MiB for the last four cycles. All six observed child PIDs exited. This short check does not characterize a multi-day leak rate.
- A second application process reopened the first process’s temporary state on UNO Q and recovered the PIN, answer-length preference, mission chat, radar base and target, unacknowledged Echo entry and water reading. Focused tests also exercised mission guard/progress persistence, blackout recovery and receipt binding. The active WLAN profile had autoconnect enabled; a radio disconnect was not forced.
- On Mac the identical model and two CPU settings were exercised separately for diagnosis. Its cold TTFT was 3.20/1.97 s at three/four threads. All performance comparisons in the table above are from the UNO Q.

## GNSS and compass

The installed service specifies no GNSS UART. The GNSS reader, like the original SURVIVE-X implementation, accepts an explicitly configured POSIX serial port and baud rate, or autodetects one unique u-blox by-id receiver. The board exposed no USB serial/by-id receiver or kernel GNSS device. The third SoC UART was inspected as well as the two exposed Qualcomm TTYs:

| Board interface | Actual assignment |
|---|---|
| serial0 / ttyMSM0 | Active Linux console |
| serial1 / ttyHS1 | Arduino router MCU bridge, 115200 baud |
| serial2 / serial@4a8c000 | Device-tree Bluetooth child, qcom,wcn3988-bt |
| ttyS0–ttyS3 | Generic 8250 devices reporting type 0 (unknown) |
| Wireless GNSS | TCP 8888 listening, no established receiver connection during inspection |

There was no configured GNSS stream from which to obtain NMEA or a validated live fix. The console and MCU bridge were left in service. This software inspection cannot establish whether an unconfigured receiver is physically attached to header pins. For a live demo, connect the existing supported wireless GNSS sender or attach a supported USB receiver. For a wired header receiver, identify its actual free Linux input and baud before setting the GNSS port. With sky visibility, verify checksummed GGA records with valid fix quality in the existing diagnostic. Manual and labeled Bengaluru demo positions remain available.

The service's selected bench compass calibration loaded successfully. Its configured declination was −1.07°. Live MCU telemetry reported 26,263 valid sensor samples, 26,259 emitted, zero errors and a 7 ms latest sample age at inspection; host compass age p95 was 423 ms. This verifies sample availability. Absolute alignment still requires a known physical reference.

## Regression, deployment and acceptance

The final full Mac regression suite ran once: 336 tests, 333 passed and three skipped. During a separate real four-thread LFM stream, 453 generated direction records traversed the production host bridge callback and dispatcher while alternating between radar and Home. Callback-through-dispatch p95 was 0.64 ms and dispatch plus tick plus native frame construction p95 was 21.82 ms. Cancelling after the first streamed content and releasing the worker took 54.46 ms; no llama-server remained. Inputs and acknowledgements in software tests were synthetic.

On the UNO Q, software-rendered home, radar, both AI chats, resource gauges, Echo, Quick Settings, keyboard and confirmation dialog all fit within 320 × 240 and the frame protocol limits. The focused board suite ran 22 tests, with 21 passes and one platform skip. Python emitted a SQLite ResourceWarning during the suite. The installed service reported a historical frame acknowledgement p95 of 1.05 s and maximum MCU paint of 464 ms, so Linux draw timings should not be used as physical TFT latency.

The final host release is staged over USB. Activate it with:

```sh
adb -s 1489185379 shell -t 'sudo bash /home/arduino/exo-v2-stage.TAw7PU/deploy/unoq/activate_host_v2.sh'
```

After activation, rotate left and right through Resource Guard and Navigation, reverse halfway, and watch the title, subtitle and Open capsule together. While a Knowledge answer is preparing, confirm that Stop responds on the physical handheld. Physical text alignment, panel latency and compass pointing accuracy remain operator acceptance items.
