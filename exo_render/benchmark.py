"""Run with python -m exo_render.benchmark. Never sends traffic to the MCU."""
import base64
import os
import resource
import sys
import time
from statistics import mean

from . import Renderer

SIZES = [(160,120), (200,150), (240,180), (288,160), (320,240)]


def benchmark():
    start = time.monotonic()
    cpu = time.process_time()
    print("size draw/read/pack ms | host preparation ms, fragment count (base64/80 vs hypothetical bin/192)")
    for w,h in SIZES:
        with Renderer(w,h,library=os.getenv("EXO_TEST_GL")) as r:
            r.render()
            samples = []
            for angle in range(30):
                raw,t = r.render(angle)
                before = time.perf_counter()
                encoded = base64.b64encode(raw)
                ascii_parts = [encoded[i:i+80] for i in range(0,len(encoded),80)]
                mid = time.perf_counter()
                binary_parts = [raw[i:i+192] for i in range(0,len(raw),192)]
                end = time.perf_counter()
                samples.append((t.draw_ms,t.read_ms,t.pack_ms,(mid-before)*1000,(end-mid)*1000))
            print(f"{w}x{h}", *(f"{mean(col):.3f}" for col in zip(*samples)),
                  len(ascii_parts),len(binary_parts))
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print("Process peak MiB", round(rss/(1048576 if sys.platform=='darwin' else 1024),2),
          "CPU seconds", round(time.process_time()-cpu,3), "wall seconds", round(time.monotonic()-start,3))


if __name__ == "__main__":
    benchmark()
