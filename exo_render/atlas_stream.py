"""Latest acknowledged ATLAS view only. Self-healing SPI3 + EGL worker."""
from contextlib import ExitStack, closing
import logging
import os
import threading
import time
import zlib

from . import Renderer
from .spi3 import CODECS, SPEEDS, Device, Sender, TransportError


class Motion:
    """Downshift only on rapid camera changes with measured link pressure."""
    def __init__(self):
        self.camera = None
        self.changed = -1.
        self.until = 0.
        self.cost = 0.

    def observe(self, camera, now):
        if camera != self.camera:
            self.until = now+.30 if self.camera and now-self.changed<.25 else 0.
            self.changed, self.camera = now,camera

    def small(self, now, fps):
        return now<self.until and self.cost>1/fps


class AtlasStream:
    FALLBACK_THRESHOLD = 3

    def __init__(self, key=None, on_health=None, request_key=None,
                 device_factory=None, renderer_factory=None, on_tx_idle=None):
        self.codec = os.environ.get("EXO_SPI3_CODEC","indexed")
        self.speed = int(os.environ.get("EXO_SPI3_MHZ","2"))
        self.gap = int(os.environ.get("EXO_SPI3_GAP_US","2000"))
        self.fps = int(os.environ.get("EXO_SPI3_FPS","15"))
        self.block = int(os.environ.get("EXO_SPI3_BLOCK","960"))
        self.coordinated = os.environ.get("EXO_SPI3_COORDINATED","1")=="1"
        self.adaptive = (self.block==960 and self.codec=="indexed" and
                         os.getenv("EXO_SPI3_ADAPTIVE","1")=="1")
        self.motion = Motion()
        if (self.block not in (512,960) or self.codec not in CODECS or self.speed not in SPEEDS or
                not 1<=self.fps<=30 or not 0<=self.gap<=20000):
            raise ValueError("invalid SPI3 options")
        self.key = key
        self._key_gen = 1 if key else 0
        self._on_health = on_health
        self._request_key = request_key
        self._device_factory = device_factory
        self._renderer_factory = renderer_factory
        self._on_tx_idle = on_tx_idle
        # Healthy ONLY after confirmed physical LCD presentation (Defect 3).
        self.healthy = False
        self.in_fallback = not bool(key)
        self._last_mode_change = 0.0
        self.view = None
        self.stop = False
        self.recoveries = 0
        self.failures = 0
        self._consecutive_failures = 0
        self.aborted_frames = 0
        self.last_error = None
        self.last_present_fps = 0.0
        self.last_present_us = 0
        self._presented_seq = 0
        self._present_wake = threading.Event()
        self._last_present_ts = None
        self._tx_active = False
        self._hud_busy = False
        self.condition = threading.Condition()
        self.worker = threading.Thread(target=self._work, name="atlas-spi3",daemon=True)
        self.worker.start()

    def tx_busy(self):
        with self.condition:
            return self._tx_active

    def set_hud_busy(self, busy):
        busy = bool(busy)
        with self.condition:
            if self._hud_busy != busy:
                self._hud_busy = busy
                self.condition.notify_all()

    def reset_session(self):
        with self.condition:
            self._presented_seq = 0
            self._consecutive_failures = 0
            self.healthy = False
            self._last_present_ts = None
            self._present_wake.set()
            self.condition.notify_all()

    def set_key(self, key):
        with self.condition:
            self.key = key
            self._key_gen += 1
            if key and self.in_fallback and self._consecutive_failures == 0:
                self.in_fallback = False
            self.condition.notify_all()

    def notify_presented(self, seq):
        with self.condition:
            if seq > self._presented_seq:
                self._presented_seq = seq
            self._present_wake.set()

    def _is_presented(self, seq):
        with self.condition:
            return self._presented_seq >= seq

    def _set_mode(self, healthy, fallback):
        changed = False
        now = time.monotonic()
        with self.condition:
            if not fallback and self.in_fallback and (now - self._last_mode_change) < 2.0 and not healthy:
                return
            if self.healthy != healthy or self.in_fallback != fallback:
                self.healthy = healthy
                self.in_fallback = fallback
                self._last_mode_change = now
                changed = True
        if changed and self._on_health:
            self._on_health(healthy)

    def update(self, app, encoder, active):
        view = None
        h = getattr(app,"handheld",None)
        if (active and h and app.current_screen.name=="ATLAS" and h.atlas_sites and
                getattr(h,"atlas_asset_ok",True) and
                not (h.modal or h.editor or h.overlay or getattr(h,"page",0)) and
                encoder and not encoder.pending and
                encoder.baseline and encoder.baseline[0]=="ATLAS"):
            lon = getattr(h, "atlas_lon", h.atlas_sites[h.atlas_index]["lon"])
            lat = getattr(h, "atlas_lat", h.atlas_sites[h.atlas_index]["lat"])
            zoom = getattr(h, "atlas_zoom", 0.58)
            site = h.atlas_sites[h.atlas_index]
            token = getattr(encoder, "atlas_token", None)
            if not isinstance(token, int) or token <= 0:
                token = zlib.crc32(encoder.session.encode("ascii")) ^ encoder.acknowledged
            if token:
                view = (token, round(lon, 4), round(lat, 4), round(zoom, 4), site["lon"], site["lat"], getattr(h,"atlas_body","moon"))
        if (active and h and app.current_screen.name=="ODYSSEY" and encoder and
                getattr(encoder,"viewport_owner",None)=="ODYSSEY" and
                encoder.baseline and encoder.baseline[0]=="ATLAS" and encoder.atlas_token):
            from exo_odyssey import viewport
            if viewport(h):
                view = (encoder.atlas_token,h.descent.flight_view(),"odyssey")
        with self.condition:
            if self.adaptive and h and app.current_screen.name=="ATLAS" and h.atlas_sites and not getattr(h,"page",0):
                lon = getattr(h, "atlas_lon", h.atlas_sites[h.atlas_index]["lon"])
                lat = getattr(h, "atlas_lat", h.atlas_sites[h.atlas_index]["lat"])
                zoom = getattr(h, "atlas_zoom", 0.58)
                self.motion.observe((round(lon, 4), round(lat, 4), round(zoom, 4)), time.monotonic())
            if view!=self.view:
                self.view = view
                self._present_wake.set()
                self.condition.notify_all()

    def close(self):
        with self.condition:
            self.stop = True
            self.view = None
            self._present_wake.set()
            self.condition.notify_all()
        self.worker.join(timeout=3)

    def _renegotiate_key(self, previous_key=None):
        if not self._request_key:
            with self.condition:
                return self.key
        with self.condition:
            seen_gen = self._key_gen
        self._request_key()
        deadline = time.monotonic() + 2.5
        with self.condition:
            while not self.stop and time.monotonic() < deadline:
                if self._key_gen > seen_gen:
                    return self.key
                self.condition.wait(0.1)
            return self.key if self._key_gen > seen_gen else None

    def _work(self):
        backoff = 0.25
        while not self.stop:
            with self.condition:
                self.condition.wait_for(
                    lambda: self.stop or (self.view is not None and not self._hud_busy)
                )
                if self.stop:
                    return
                key = self.key
            if not key:
                self._set_mode(False, True)
                key = self._renegotiate_key(None)
                if not key:
                    with self.condition:
                        self.condition.wait(backoff)
                    backoff = min(5.0, backoff * 2.0)
                    continue
            try:
                dev_cls = self._device_factory or Device
                ren_cls = self._renderer_factory or Renderer
                with closing(dev_cls(self.speed, self.block)) as device, ExitStack() as textures:
                    current_body = None
                    sender = Sender(device, 2, key, self.gap)
                    sender.poll_commit = not self.coordinated
                    backoff = 0.25
                    last = None
                    due = 0.0
                    refine = False
                    while not self.stop:
                        with self.condition:
                            if self.key != key:
                                break
                            timeout = max(0, self.motion.until - time.monotonic()) if refine and last and last[-1]!="odyssey" else None
                            self.condition.wait_for(
                                lambda: self.stop or self.key != key or (self.view != last and not self._hud_busy),
                                timeout,
                            )
                            if self.stop or not self.view or self.key != key:
                                break
                            if self._hud_busy:
                                continue
                            wait_due = max(0, due - time.monotonic())
                            if wait_due:
                                self.condition.wait_for(
                                    lambda: self.stop or not self.view or self.key != key or self._hud_busy,
                                    wait_due,
                                )
                            if self.stop or not self.view or self.key != key:
                                break
                            if self._hud_busy:
                                continue
                            last = self.view
                            flight = last[-1]=="odyssey"
                            refine = self.adaptive and (
                                (0<self.last_present_fps<8) if flight else
                                self.motion.small(time.monotonic(), self.fps))
                        token,body = last[0],last[-1]
                        if current_body != body:
                            textures.close()
                            renderer = textures.enter_context(ren_cls() if body=="moon" else ren_cls(body=body))
                            current_body = body
                        due = time.monotonic() + 1.0 / self.fps
                        opts = {"size": (120, 90)} if refine else {}
                        if flight:
                            raw, _ = renderer.render_flight(last[1],**opts)
                        else:
                            from exo_planets import BODIES
                            _,lon,lat,zoom,site_lon,site_lat,_ = last
                            if BODIES[body].giant:
                                site_lon,site_lat = lon+180,-lat
                            raw, _ = renderer.render(lon,lat,zoom,lon+35,site_lon,site_lat,**opts)

                        def superseded():
                            current = self.view
                            if self.stop or not current:
                                return True
                            if flight:
                                # Let a sampled flight frame finish while physics advances.
                                return (current[0]!=token or current[-1]!=body or
                                        current[1][-1]!=last[1][-1])
                            return current!=last
                        for attempt in range(2):
                            with self.condition:
                                if self.stop or not self.view or self.key != key or self._hud_busy:
                                    if self._hud_busy:
                                        last = None
                                    break
                                self._tx_active = True
                            try:
                                if self.coordinated:
                                    sender.wait_idle()
                                start = time.monotonic()
                                self._present_wake.clear()
                                sent_bytes = sender.send(raw, self.codec, token, superseded)
                                if sent_bytes is None:
                                    self.aborted_frames += 1
                                    last = None
                                    break
                                tx_done = time.monotonic()
                                sent_seq = getattr(sender, "sent_seq", None)
                                seq = sent_seq if isinstance(sent_seq, int) and sent_seq > 0 else sender.last.seq
                                if self.coordinated:
                                    ack = sender.wait_presented(
                                        seq,
                                        wake_event=self._present_wake,
                                        is_presented=self._is_presented,
                                        cancelled=lambda: self.stop,
                                    )
                                    if ack is None:
                                        break
                                done_m = time.monotonic()
                                if seq > self._presented_seq:
                                    self._presented_seq = seq
                                if not refine:
                                    self.motion.cost = done_m - start
                                self._consecutive_failures = 0
                                self._set_mode(True, False)
                                pus = getattr(getattr(sender, "last", None), "present_us", 0)
                                if isinstance(pus, int) and pus > 0:
                                    self.last_present_us = pus
                                else:
                                    self.last_present_us = max(1, int((done_m - tx_done) * 1e6))
                                if self._last_present_ts is not None:
                                    dt = done_m - self._last_present_ts
                                    if dt > 0:
                                        self.last_present_fps = 1.0 / dt
                                self._last_present_ts = done_m
                                backoff = 0.25
                                break
                            except TransportError as exc:
                                if self.stop or self.view is None or self.key != key:
                                    break
                                if attempt == 0:
                                    sender.sync()
                                    if self.view != last:
                                        last = None
                                        break
                                else:
                                    raise
                            finally:
                                with self.condition:
                                    self._tx_active = False
                                    self.condition.notify_all()
                                if self._on_tx_idle:
                                    self._on_tx_idle()
            except Exception as exc:
                self.failures += 1
                self._consecutive_failures += 1
                self.last_error = str(exc)
                # Retain the last presented textured frame across brief recovery attempts
                # to prevent immediate vector fallback flickering.
                keep_frame = bool(
                    self._presented_seq > 0 and self._consecutive_failures < self.FALLBACK_THRESHOLD
                )
                self._set_mode(False, not keep_frame)
                logging.warning(
                    "ATLAS SPI3 recovering (%s/%s, retain=%s): %s",
                    self._consecutive_failures, self.failures, keep_frame, exc,
                )
                if self.stop:
                    return
                new_key = self._renegotiate_key(key)
                if not new_key:
                    with self.condition:
                        self.key = None
                    self._set_mode(False, True)
                with self.condition:
                    self.condition.wait(backoff)
                backoff = min(5.0, backoff * 2.0)
                self.recoveries += 1
                # Leave sustained fallback only after backoff when a valid key exists.
                with self.condition:
                    if self.in_fallback and new_key:
                        self.in_fallback = False
                if self._on_health:
                    self._on_health(False)
