"""Headless receiver only. Records confirmed useful bytes, not physical LCD FPS."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import threading
import time
from collections import deque
from contextlib import closing
from .spi3 import Device, Sender, TransportError, capability, CODECS, SPEEDS, MASK, RAW, STAGES


def p95(values):
    return round(sorted(values)[math.ceil(.95*len(values))-1],3) if values else None


def profile(before,after):
    if not before.profile or not after.profile:
        return {}
    result = {}
    for i,name in enumerate(STAGES):
        pos = 3*i
        total,count = [(after.profile[j]-before.profile[j])&MASK for j in (pos,pos+1)]
        result[name] = dict(samples=count,mean_us=round(total/count,2) if count else None,
                            boot_peak_us=after.profile[pos+2])
    return result


def run(bridge, speed, gap, seconds, codec, frames, block=512, adaptive=False, overlap=False, near=False):
    key = capability(bridge,1,block)
    uart = deque(maxlen=1024)
    errors = deque(maxlen=1024)
    stop = threading.Event()

    def probe():
        while not stop.is_set():
            start = time.monotonic()
            try:
                answer = bridge.call("sx_mag_telemetry", timeout=.35)
                if "valid" not in json.loads(answer):
                    raise TransportError("unexpected RPC response")
                uart.append(1000*(time.monotonic()-start))
            except Exception as exc:
                errors.append(str(exc)[:100])
            stop.wait(.2)

    with closing(Device(speed,block)) as dev:
        sender = Sender(dev,1,key,gap)
        # First MISO was armed before this process opened the device. A poll
        # expires old partial transfers. Record both snapshots separately.
        first = sender.last
        before = sender.sync()
        if before.active or before.status==7:
            raise TransportError("receiver is still processing another transfer")
        monitor = threading.Thread(target=probe,daemon=True)
        monitor.start()
        good = failed = useful = decoded = small_count = 0
        from .atlas_stream import Motion
        motion = Motion()
        initial = sender.stats.copy()
        ioctl_start = dev.ioctl_ns
        times = deque(maxlen=4096)
        failure = None
        def render_at(index):
            instant = time.monotonic()
            angle = 30*math.sin(index*.06) if near else (index*15)%360
            motion.observe((angle,0),instant)
            small = adaptive and motion.small(instant,15)
            return instant, frames(east=angle,size=(120,90) if small else None)[0]

        def transmit(raw):
            size = sender.send(raw,codec)
            return size,time.monotonic()

        # At most one in-flight transfer plus one prospective motion sample.
        # The EGL context never crosses threads. No frame can bypass its ACK.
        worker = ThreadPoolExecutor(max_workers=1) if overlap else None
        ahead = None
        start = time.monotonic()
        try:
            while time.monotonic()-start < seconds:
                t = time.monotonic()
                try:
                    index = good+failed
                    if callable(frames):
                        t,raw = ahead if ahead is not None else render_at(index)
                    else:
                        raw = frames[index%len(frames)]
                    tx = time.monotonic()
                    if worker:
                        job = worker.submit(transmit,raw)
                        ahead = render_at(index+1)
                        size,committed = job.result()
                    else:
                        size,committed = transmit(raw)
                    useful += size
                    decoded += len(raw)
                    if len(raw)==RAW:
                        motion.cost = committed-tx
                    else:
                        small_count += 1
                except TransportError as exc:
                    failed += 1
                    failure = str(exc)
                    sender.sync()
                    if failed>=5:
                        break
                else:
                    good += 1
                    times.append(1000*(committed-t))
        finally:
            elapsed = time.monotonic()-start
            stop.set()
            monitor.join(1)
            if worker:
                worker.shutdown()
        host = {k:v-initial[k] for k,v in sender.stats.items()}
        host["ioctl_ns"] = dev.ioctl_ns-ioctl_start
        after = sender.sync()
        counters = {k:(getattr(after,k)-getattr(before,k))&MASK
                    for k in ("crc_errors","gaps","timeouts","faults","completed")}
        return dict(preflight=dict(initial_seq=first.seq,initial_active=bool(first.active),
                                   initial_timeouts=first.timeouts,settled_timeouts=before.timeouts),
                    block=block,deferred=after.deferred,host=host,mcu=profile(before,after),
                    small_frames=small_count,adaptive=adaptive,live_render=callable(frames),
                    overlap=overlap,near_side=near,
                    useful_fps=round(good/elapsed,3),mean_payload=round(useful/good,1) if good else None,
                    requested_mhz=speed,gap_us=gap,codec=codec,seconds=round(elapsed,3),
                    acknowledged=good,failed=failed,last_error=failure,
                    payload_Bps=round(useful/elapsed),decoded_Bps=round(decoded/elapsed),
                    commit_p95_ms=p95(times),uart_calls=len(uart),uart_p95_ms=p95(uart),
                    uart_errors=len(errors),uart_last_error=errors[-1] if errors else None,**counters)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds",type=int,default=10,choices=range(1,1801),metavar="1..1800")
    parser.add_argument("--gap-us",type=int,default=2000)
    parser.add_argument("--mhz",type=int,nargs="+",choices=SPEEDS,default=[2])
    parser.add_argument("--codecs",action="store_true",help="after clean raw passes, use native LROC frames")
    parser.add_argument("--block",type=int,choices=(512,960),default=512)
    parser.add_argument("--motion",action="store_true",help="live GPU render and indexed transport")
    parser.add_argument("--adaptive",action="store_true",help="also run motion with adaptive quality")
    parser.add_argument("--overlap",action="store_true",help="render one motion sample during transfer")
    parser.add_argument("--near",action="store_true",help="oscillate over the near side in live motion")
    args = parser.parse_args()
    if (args.overlap or args.near) and not (args.motion or args.adaptive):
        parser.error("use --motion or --adaptive for live options")
    if args.adaptive and args.block!=960:
        parser.error("adaptive mode requires 960-byte firmware")
    if not 2000<=args.gap_us<=20000:
        parser.error("safe range is 2000..20000 us")
    from arduino.router_bridge import Bridge
    bridge = Bridge()
    if not bridge.connect(timeout=2):
        raise SystemExit("Router unavailable")
    try:
        raw = [bytes(range(256))*150, bytes(reversed(range(256)))*150]
        clean = []
        for speed in args.mhz:
            try:
                result = run(bridge,speed,args.gap_us,args.seconds,"raw",raw,args.block)
            except Exception as exc:
                print(json.dumps(dict(requested_mhz=speed,error=str(exc))),flush=True)
                continue
            print(json.dumps(result),flush=True)
            if (result["acknowledged"] and result["uart_calls"] and
                    result["completed"]==result["acknowledged"] and
                    not any(result[k] for k in ("failed","crc_errors","gaps","timeouts","faults","uart_errors"))):
                clean.append(speed)
        if not clean:
            raise SystemExit("No clean raw transfer. Check logs, clock and rearm gap.")
        if args.codecs:
            from . import Renderer
            with Renderer() as renderer:
                frames = [renderer.render(east=i*15)[0] for i in range(12)]
            for speed in clean:
                for codec in CODECS[1:]:
                    print(json.dumps(run(bridge,speed,args.gap_us,args.seconds,codec,frames,args.block)),flush=True)
        if args.motion or args.adaptive:
            from . import Renderer
            with Renderer() as renderer:
                for speed in clean:
                    for adaptive in ([False,True] if args.adaptive else [False]):
                        print(json.dumps(run(bridge,speed,args.gap_us,args.seconds,"indexed",
                                             renderer.render,args.block,adaptive,args.overlap,args.near)),flush=True)
    finally:
        bridge.disconnect()


if __name__ == "__main__":
    main()
