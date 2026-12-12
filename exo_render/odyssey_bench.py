"""Offscreen ODYSSEY GPU benchmark. Does not open the SPI or UART devices."""
import json
import math
import os
import resource
import statistics
import sys
from time import perf_counter

from . import Renderer


def run():
    with Renderer(body="odyssey",library=os.getenv("EXO_TEST_GL")) as renderer:
        for width,height in ((160,120),(120,90)):
            for camera in (0,1):
                state=(4,16,-.7,6,.58,24,camera)
                for _ in range(8):
                    renderer.render_flight(state,size=(width,height))
                wall,draw,read,pack=[],[],[],[]
                for i in range(120):
                    state=(10*math.sin(i/18),max(4,38-i*.26),-.7,9*math.sin(i/18),.58,24,camera)
                    start=perf_counter()
                    _,timing=renderer.render_flight(state,size=(width,height))
                    wall.append(1000*(perf_counter()-start))
                    draw.append(timing.draw_ms)
                    read.append(timing.read_ms)
                    pack.append(timing.pack_ms)
                print(json.dumps(dict(camera=("cockpit" if camera else "chase"),size=[width,height],
                                      frames=len(wall),mean_ms=round(statistics.mean(wall),3),
                                      p95_ms=round(sorted(wall)[math.ceil(.95*len(wall))-1],3),
                                      draw_ms=round(statistics.mean(draw),3),
                                      read_ms=round(statistics.mean(read),3),
                                      pack_ms=round(statistics.mean(pack),3),
                                      peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/
                                                         (1048576 if sys.platform=="darwin" else 1024),2))),
                      flush=True)


if __name__=="__main__":
    run()
