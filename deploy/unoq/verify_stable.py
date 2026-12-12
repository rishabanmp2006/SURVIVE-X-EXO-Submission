"""Read-only health sampler. Never log positions, sessions or pairing information."""
import json
import subprocess
import sys
import time
from arduino.router_bridge import Bridge

bridge = Bridge()
deadline = time.monotonic() + int(sys.argv[1])
start = None
seen = 0
while time.monotonic() < deadline:
    time.sleep(2)
    try:
        if not bridge.connect(timeout=.5):
            continue
        capability = bridge.call('sx_spi3', timeout=.7).split(':')
        m = json.loads(bridge.call('sx_mag_telemetry', timeout=.7))
        if capability[:4] != ['SX3','2','960','2'] or m.get('parts') != 2:
            continue
        gps = json.loads(bridge.call('sx_gps_diag', timeout=.7))
        joy = json.loads(bridge.call('sx_joy_diag', timeout=.7))
        frames = sum(m['ui'][k] for k in ('nf','np'))
        if start is None:
            start = frames
        print(json.dumps(dict(spi=capability[:4], gps=gps, joy=joy['health'], enc=joy['enc_health'],
                              frames=frames, **{k:m[k] for k in ('phase','valid','id','age','rec','err','atlas_frames','spi3_faults')})),flush=True)
        seen += 1
    except Exception as exc:
        print(type(exc).__name__, flush=True)
if seen < 2 or frames < 1 or m["spi3_faults"]:
    raise SystemExit('Missing compatible display frames or SPI3 fault')
subprocess.run(['systemctl','is-active','exo-v2','arduino-router'],check=True)
