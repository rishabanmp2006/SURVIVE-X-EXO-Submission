"""Non-blocking profile 3 host over Arduino Router Bridge RPC.

The MCU endpoint described in STAGE6.md is still scaffolding. This module can be
exercised with an injected mock without installing the Arduino target SDK.
"""
import json
import os
import logging
import queue
import re
import threading
import time
import uuid

from wokwi.display_adapter import ActionReceiver, IncrementalEncoder

PART_BYTES = 80
MAX_RECORD_BYTES = 639
MAX_TRANSACTION_RECORDS = 130


class BridgeLink:
    def __init__(self, bridge_factory=None, clock=time.monotonic, calibrator=None, sensor_only=False, touch_points=None, ui_metrics=False, joystick_enabled=True, encoder_enabled=True, nav_lease_sync=False):
        self.diag_page = 0
        self.tagged = False
        self.record_tag = uuid.uuid4().int & 0x7ffffff
        self.ui_metrics = ui_metrics
        self.nav_lease_sync = bool(nav_lease_sync)
        self.joystick_enabled = bool(joystick_enabled)
        self.encoder_enabled = bool(encoder_enabled)
        self.touch_points = touch_points
        self.touch_layouts = {}
        self.touch_trace = None
        self.touch_wake = threading.Event()
        self.trace_frame_mode = None
        if touch_points is not None:
            from touch_calibration import transform, get_affine_coefficients
            transform(touch_points, 0, 0)
            self.touch_mapping = {"affine": get_affine_coefficients(touch_points)}
        self.sensor_only = sensor_only
        self.compass_lock = threading.Lock()
        self.latest_compass = None
        self.compass_seq = 0
        self.compass_sample_count = 0
        self.last_backup_sample_count = 0
        self.confirmed = False
        self.sensors = None
        self.clock = clock
        self.max_input_delay_ms = 0
        self.coalesced_compass = 0
        self.stale_compass_samples = 0
        self.dropped_touches = 0
        self.touch_latencies_ms = []
        self.compass_ages_ms = []
        self.frame_latencies_ms = []
        self.frame_modes = {"FULL": 0, "DELTA": 0}
        self.tx_stats = {}
        self.latest_telemetry = None
        self.last_telemetry_ts = None
        self.telemetry_fail_count = 0
        self.nav_lease_tx_count = 0
        self.nav_lease_fail_count = 0
        self.last_tx_target_deg = None
        self.last_tx_target_ts = None
        self.last_mcu_accepted_target = None
        self.last_nav_lease_err = ""
        self._lease_lock = threading.Lock()
        self._pending_nav_lease = None
        self._last_nav_lease_sent_at = 0.0
        self._last_nav_lease_target = None
        self.last_compass_assessment = None
        self.last_compass_sample_mono = None
        self._compass_sample_times = []
        self.joy_config = None
        self.joy_config_ok = False
        self.controls_config_ok = True
        self.peripheral_status = {'joy': 0, 'enc': 0, 'faults': 0}
        self.suppressed_actions = 0
        self._recent_dir_actions = []
        self._layout_display = None
        self.bridge_factory = bridge_factory or self._official_bridge
        if calibrator is None:
            from compass_calibration import CompassCalibrator
            self.calibrator = CompassCalibrator()
        else:
            self.calibrator = calibrator
        self.events = queue.Queue(maxsize=128)
        self.work = queue.Queue(maxsize=1)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.encoder = None
        self.actions = ActionReceiver()
        self.dirty = True
        self.active = False
        self.connected = False
        self.sending = False
        self.last_send = 0.0
        self.last_contact = 0.0
        self.error = 'Bridge starting'
        self.spi3 = None
        self._spi3_want_key = threading.Event()
        self._spi3_health_changed = threading.Event()
        self.thread.start()

    def _on_spi3_health(self, _healthy):
        self._spi3_health_changed.set()
        self.touch_wake.set()

    @staticmethod
    def _official_bridge():
        from arduino.router_bridge import Bridge
        return Bridge()

    def _event(self, kind, session, frame_id, action, seq):
        # RPC handler performs no nested Bridge calls and never blocks.
        raw_point = None
        if kind == 'touchraw':
            if self.touch_points is None or not isinstance(action,str):
                return False
            match = re.fullmatch(r'(down|move|up),([0-9]{1,4}),([0-9]{1,4})',action)
            if not match or max(int(match[2]),int(match[3]))>4095:
                return False
            from touch_calibration import transform
            raw_point = int(match[2]), int(match[3])
            x,y = transform(self.touch_mapping,*raw_point)
            kind,action = 'touch',f'{match[1]},{x},{y}'
        max_action_len = 32 if kind in ('compass', 'resync', 'periph') else 16
        if kind == 'gps':
            if (self.active and self.encoder and session == self.encoder.session and
                    isinstance(action, str) and re.fullmatch(r'\$[A-Z]{2}GGA,[ -~]{1,110}\*[0-9A-Fa-f]{2}', action)):
                try:
                    self.events.put_nowait(('gga', session, action, self.clock()))
                    return True
                except queue.Full:
                    pass
            return False
        if (kind not in ('ack', 'resync', 'action', 'touch', 'boot', 'compass', 'periph', 'atlas_done')
                or not isinstance(session,str)
                or len(session)>23 or type(frame_id) is not int or not 0 <= frame_id <= 0xffffffff
                or type(seq) is not int or not 0 < seq <= 0xffffffff
                or not isinstance(action,str) or len(action)>max_action_len):
            return False
        if kind=='touch':
            match=re.fullmatch(r'(down|move|up),([0-9]{1,3}),([0-9]{1,3})',action)
            if not match or int(match[2])>=320 or int(match[3])>=240:
                return False
        if kind == 'compass':
            if not re.fullmatch(r'-?[0-9]{1,5}(?:,-?[0-9]{1,5}){2}', action):
                return False
            axes = tuple(map(int, action.split(',')))
            if not any(axes) or any(v < -32768 or v > 32767 for v in axes):
                return False
            with self.compass_lock:
                if self.encoder and (not self.active or session != self.encoder.session):
                    return False
                if seq <= self.compass_seq or (self.latest_compass and seq <= self.latest_compass[1]):
                    return False
                if self.latest_compass:
                    self.coalesced_compass += 1
                self.latest_compass = session, seq, frame_id, axes, self.clock()
            return True
        if kind == 'atlas_done':
            spi3 = getattr(self, 'spi3', None)
            enc = getattr(self, 'encoder', None)
            if spi3 and enc and session == enc.session:
                spi3.notify_presented(frame_id)
            return True
        if kind == 'periph':
            try:
                self.events.put_nowait(('event', kind, session, frame_id, action, seq, self.clock()))
                return True
            except queue.Full:
                return False
        if kind == 'action' and not self.joystick_enabled and not self.encoder_enabled:
            return False
        if kind == 'touch' and action.startswith('move,') and self.events.qsize() >= 32:
            return False  # Preserve capacity for press/release and control acknowledgements.
        try:
            packet = ('event', kind, session, frame_id, action, seq, self.clock())
            self.events.put_nowait(packet + (raw_point,) if raw_point else packet)
            if kind in ("touch","action"):
                self.touch_wake.set()
            return True
        except queue.Full:
            # A dropped event makes the displayed baseline uncertain.
            self.stop.set()
            return False

    def _transmit_records(self, bridge, records, timeout=5.0):
        started = time.monotonic()
        calls = retries = wire_bytes = 0
        for record in records:
            # A long display transaction must not age every subsequent compass echo.
            if '"kind":"draw"' in record or '"kind":"frame_end"' in record:
                record = re.sub(r'"t_ms":[0-9]+', lambda _: '"t_ms":'+str(int(self.clock()*1000)&0xffffffff),
                                record, count=1)
            raw = record.encode('ascii')
            if len(raw) > MAX_RECORD_BYTES:
                raise ValueError('record exceeds receiver buffer')
            pieces = [raw[i:i+PART_BYTES].decode('ascii') for i in range(0, len(raw), PART_BYTES)]
            self.record_tag = self.record_tag % 0x7ffffff + 1
            count = len(pieces) | (self.record_tag << 4 if self.tagged else 0)
            for index, piece in enumerate(pieces):
                accepted = False
                last_status = None
                reject_attempts = 0
                deadline = self.clock() + timeout
                attempts = 0
                while self.clock() < deadline:
                    calls += 1
                    retries += int(attempts > 0)
                    attempts += 1
                    wire_bytes += len(piece)
                    try:
                        res = bridge.call('sx_part', index, count, piece, timeout=0.5)
                        if res is True or (isinstance(res, str) and res.startswith('OK')):
                            accepted = True
                            last_status = res
                            break
                        last_status = res
                        if isinstance(res, str) and res == 'ERR:BUSY':
                            time.sleep(0.005)
                            continue
                        elif isinstance(res, str) and res.startswith('ERR:'):
                            raise RuntimeError(f'MCU rejected fragment [{index}/{len(pieces)}]: {res}')
                        elif res is False:
                            reject_attempts += 1
                            if reject_attempts >= 3:
                                raise RuntimeError(f'MCU rejected fragment [{index}/{len(pieces)}]: returned false')
                    except Exception as exc:
                        if 'MCU rejected fragment' in str(exc):
                            raise
                        last_status = str(exc)
                        reject_attempts += 1
                        if reject_attempts >= 3:
                            raise RuntimeError(f'MCU rejected fragment [{index}/{len(pieces)}]: {last_status}')
                    time.sleep(0.005)
                if not accepted:
                    raise RuntimeError(f'MCU rejected fragment [{index}/{len(pieces)}]: {last_status or "transmission deadline exceeded"}')
        if len(records) > 1:
            self.tx_stats = dict(calls=calls, retries=retries, payload_bytes=wire_bytes,
                                 rpc_ms=round((time.monotonic()-started)*1000, 1))
        self.events.put(('sent',))

    def _worker(self):
        bridge = None
        last_telemetry_poll = 0.0
        try:
            bridge = self.bridge_factory()
            bridge.provide('sx_event', self._event)
            while not self.stop.is_set():
                if not bridge.connect(timeout=0.5):
                    self.stop.wait(0.5)
                    continue
                self.tagged = False
                next_diag = 0
                spi_key = None
                if not self.sensor_only and os.getenv("EXO_SPI3_GRAPHICS") == "1":
                    try:
                        from exo_render.spi3 import capability
                        spi_key = capability(bridge, 2, int(os.getenv("EXO_SPI3_BLOCK","960")))
                    except Exception as exc:
                        logging.warning("ATLAS vector fallback: %s", exc)
                self.events.put(('connected', spi_key))
                while not self.stop.is_set():
                    now_t = time.monotonic()
                    tel_interval = 0.25 if (self.sensor_only or self.diag_page == 13) else 1.0
                    if (self.sensor_only or self.ui_metrics or self.diag_page == 13) and (now_t - last_telemetry_poll >= tel_interval):
                        last_telemetry_poll = now_t
                        try:
                            t_res = bridge.call('sx_mag_telemetry', timeout=0.3)
                            if isinstance(t_res, str) and (t_res.startswith('{') or t_res.startswith('OK')):
                                self.tagged = '"parts":2' in t_res
                                self.events.put(('telemetry', t_res, now_t))
                        except Exception:
                            self.events.put(('telemetry_err',))

                    page = self.diag_page
                    if page in (5, 11, 14) and now_t >= next_diag:
                        next_diag = now_t + (.12 if page in (5, 11) else 1)
                        try:
                            result = json.loads(bridge.call('sx_joy_diag' if page in (5, 11) else 'sx_gps_diag', timeout=.35))
                        except Exception:
                            result = None
                        self.events.put(('diagnostic', page, result, now_t))
                    lease_req = None
                    with self._lease_lock:
                        lease_req, self._pending_nav_lease = self._pending_nav_lease, None
                    if lease_req is not None:
                        l_sess, l_tgt, l_ttl = lease_req
                        try:
                            l_res = bridge.call('sx_nav_lease', l_sess, float(l_tgt), int(l_ttl), timeout=0.3)
                            if isinstance(l_res, str) and l_res.startswith('OK'):
                                self.events.put(('nav_lease_ack', l_sess, l_tgt, l_ttl, l_res, now_t))
                            else:
                                self.events.put(('nav_lease_err', str(l_res)))
                        except Exception as exc:
                            self.events.put(('nav_lease_err', str(exc)[:80]))

                    if self._spi3_want_key.is_set():
                        self._spi3_want_key.clear()
                        if not self.sensor_only and os.getenv("EXO_SPI3_GRAPHICS") == "1":
                            try:
                                from exo_render.spi3 import capability
                                new_key = capability(bridge, 2, int(os.getenv("EXO_SPI3_BLOCK","960")))
                                self.events.put(('spi3_key', new_key))
                                self.touch_wake.set()
                            except Exception as exc:
                                logging.warning("ATLAS SPI3 renegotiation pending: %s", exc)

                    try:
                        records = self.work.get(timeout=0.02)
                    except queue.Empty:
                        continue
                    try:
                        if isinstance(records, tuple) and records and records[0] == 'joy_config':
                            _, cfg = records
                            joy_ok = False
                            try:
                                res = bridge.call('sx_joy_config', int(cfg['center_x']), int(cfg['center_y']),
                                                  int(cfg['deadzone']), int(cfg['trigger']),
                                                  int(bool(cfg.get('invert_x'))), int(bool(cfg.get('invert_y'))),
                                                  int(bool(cfg.get('swap_axes'))), timeout=0.5)
                                joy_ok = (res is True or (isinstance(res, str) and res.startswith('OK')))
                                if joy_ok:
                                    for rpc, rpc_args in (
                                        ('sx_joy_bounds', (int(cfg['min_x']), int(cfg['max_x']), int(cfg['min_y']), int(cfg['max_y']))),
                                        ('sx_joy_repeat', (int(cfg.get('repeat_initial_ms', 450)), int(cfg.get('repeat_interval_ms', 220)))),
                                        ('sx_enc_config', (int(bool(cfg.get('encoder_invert', False))),)),
                                    ):
                                        try:
                                            reply = bridge.call(rpc, *rpc_args, timeout=0.3)
                                            joy_ok &= reply is True or str(reply).startswith("OK")
                                        except Exception:
                                            joy_ok = False
                            except Exception:
                                joy_ok = False
                            self.events.put(('joy_config_ack', joy_ok))
                            self.events.put(('sent',))
                        elif isinstance(records, tuple) and records and records[0] == 'controls_config':
                            _, joy_en, enc_en = records
                            ctrl_ok = False
                            try:
                                res = bridge.call('sx_controls_config', int(bool(joy_en)), int(bool(enc_en)), timeout=0.5)
                                ctrl_ok = (res is True or (isinstance(res, str) and res.startswith('OK')))
                            except Exception:
                                ctrl_ok = False
                            self.events.put(('controls_config_ack', ctrl_ok))
                            self.events.put(('sent',))
                        elif isinstance(records, tuple) and records and records[0] == 'boot_status':
                            _, stage, detail, ready = records
                            try:
                                bridge.call('sx_boot_status', str(stage)[:23], str(detail)[:35], bool(ready), timeout=0.5)
                            except Exception:
                                pass
                            self.events.put(('sent',))
                        elif isinstance(records, tuple) and records and records[0] == 'sensor_heartbeat':
                            _, session, tick = records
                            heartbeat_ok = False
                            try:
                                res = bridge.call('sx_sensor_heartbeat', session, tick, timeout=0.5)
                                if isinstance(res, str) and res.startswith('OK'):
                                    self.events.put(('sensor_ack', session, tick, res))
                                    self.events.put(('sent',))
                                    heartbeat_ok = True
                            except Exception:
                                pass
                            if not heartbeat_ok:
                                if self.encoder and self.encoder.baseline is None:
                                    fallback = [self.encoder.hello(tick)]
                                elif self.encoder:
                                    fallback = [self.encoder.packet('ping', {'frame_id': 0}, tick)]
                                else:
                                    fallback = [json.dumps({'v': 1, 'kind': 'ping', 'session': session, 't_ms': tick, 'body': {'frame_id': 0}})]
                                self._transmit_records(bridge, fallback)
                        else:
                            self._transmit_records(bridge, records)
                    except Exception as exc:
                        self.events.put(('failed', str(exc)[:160]))
                        self.stop.wait(0.5)
                        break
        except Exception as exc:
            try: self.events.put_nowait(('failed', str(exc)[:160]))
            except queue.Full: pass
        finally:
            if bridge is not None:
                try: bridge.disconnect()
                except Exception: pass

    def _ingest_compass_sample(self, raw_xyz, age_ms):
        if not self.sensors:
            return
        now_m = self.clock()
        self._compass_sample_times.append(now_m)
        self._compass_sample_times = [t for t in self._compass_sample_times if now_m - t <= 2.0]
        rate_hz = None
        if len(self._compass_sample_times) >= 3:
            dt = self._compass_sample_times[-1] - self._compass_sample_times[0]
            if dt > 0.05:
                rate_hz = round((len(self._compass_sample_times) - 1) / dt, 1)
        if getattr(self.calibrator, 'calibrating', False):
            heading, calibrated = self.calibrator.add_sample(*raw_xyz)
            info = self.calibrator.assess_sample(*raw_xyz) if hasattr(self.calibrator, 'assess_sample') else {}
        elif hasattr(self.calibrator, 'assess_sample'):
            info = self.calibrator.assess_sample(*raw_xyz)
            heading = info.get('heading_deg')
            calibrated = bool(info.get('is_calibrated'))
        else:
            heading, calibrated = self.calibrator.measure(*raw_xyz)
            info = {}
        self.last_compass_assessment = info
        self.last_compass_sample_mono = now_m
        if heading is None:
            self.sensors.disconnect_compass()
            return
        base_time = self.sensors.clock() if hasattr(self.sensors, 'clock') else time.time()
        sample_ts = base_time - age_ms / 1000.0
        try:
            self.sensors.compass_sample(
                heading,
                calibrated,
                sample_ts,
                field_mag=info.get('field_mag_xy'),
                ref_field_mag=info.get('ref_field_mag'),
                magnetic_disturbance=bool(info.get('disturbance', False)),
                disturbance_reason=str(info.get('disturbance_reason', '')),
                cal_status=str(info.get('cal_status', 'VERIFIED' if calibrated else 'UNCALIBRATED')),
                alignment_verified=bool(info.get('alignment_verified', getattr(self.calibrator, 'alignment_verified', False))),
                sensor_rate_hz=rate_hz,
            )
        except TypeError:
            self.sensors.compass_sample(heading, calibrated, sample_ts)
        self.compass_sample_count += 1

    def send_nav_lease(self, target_deg, ttl_ms=2500):
        """Queue a non-blocking MCU dial lease update without disturbing frame transmission."""
        if not self.active or not self.encoder:
            return False
        norm_tgt = 0.0 if target_deg is None else (float(target_deg) % 360.0)
        ttl = max(0, min(int(ttl_ms), 3000))
        with self._lease_lock:
            self._pending_nav_lease = (self.encoder.session, round(norm_tgt, 2), ttl)
        self.nav_lease_tx_count += 1
        self._last_nav_lease_sent_at = self.clock()
        self._last_nav_lease_target = None if ttl == 0 else norm_tgt
        return True

    def live_sample_rate_hz(self):
        now_m = self.clock()
        recent = [t for t in self._compass_sample_times if now_m - t <= 2.0]
        if len(recent) < 2:
            return 0.0
        dt = recent[-1] - recent[0]
        return round((len(recent) - 1) / dt, 1) if dt > 0.05 else 0.0

    def _clear_compass(self):
        self.confirmed = False
        self.last_backup_sample_count = 0
        with self.compass_lock:
            self.latest_compass = None
            self.compass_seq = 0
        if self.sensors:
            self.sensors.disconnect_compass()

    def _new_session(self):
        self._clear_compass()
        self.touch_seq = 0
        self.touch_frame = None
        self.feedback_center = None
        self.encoder = IncrementalEncoder('sx-' + uuid.uuid4().hex[:16])
        self.encoder.spi3_enabled = bool(self.spi3 and self.spi3.key and not self.spi3.in_fallback)
        self.encoder.touch_enabled = self.touch_points is not None
        self.touch_layouts.clear()
        self._recent_dir_actions.clear()
        self.gesture_layout = None
        if self.touch_points is not None:
            self.encoder.touch_affine = self.touch_mapping['affine']
        self.encoder.local_arrow = True
        self.actions = ActionReceiver()
        self.active = True
        self.dirty = True
        self.last_contact = self.last_send = self.clock()
        if self.sensor_only:
            self._send(('sensor_heartbeat', self.encoder.session, int(self.clock() * 1000) & 0xffffffff))
        else:
            self._send([self.encoder.hello(
                int(self.clock() * 1000) & 0xffffffff,
                controls=bool(self.joystick_enabled or self.encoder_enabled),
                joy_enabled=self.joystick_enabled,
                enc_enabled=self.encoder_enabled,
            )])

    def _send(self, records):
        if self.sending or not records:
            return False
        if isinstance(records, (list, tuple)) and len(records) > MAX_TRANSACTION_RECORDS:
            return False
        try:
            self.work.put_nowait(records)
        except queue.Full:
            return False
        self.sending = True
        self.last_send = self.clock()
        return True

    def update(self, app, dirty=False):
        """Called by the app loop; all RPC calls execute on the worker thread."""
        self.sensors = getattr(app, "live_sensors", None)
        screen = getattr(getattr(app, "current_screen", None), "name", "")
        self.diag_page = getattr(getattr(app, "handheld", None), "page", 0) if screen == "STATUS" else 0
        if getattr(app, "pending_touch_profile", None) and not self.sending and self.active:
            from touch_calibration import get_affine_coefficients
            self.touch_points = app.pending_touch_profile
            self.touch_mapping = {"affine": get_affine_coefficients(self.touch_points)}
            app.pending_touch_profile = None
            self._new_session()
        self.dirty = self.dirty or dirty
        while True:
            try: event = self.events.get_nowait()
            except queue.Empty: break
            kind = event[0]
            if kind == 'connected':
                if self.spi3:
                    self.spi3.close()
                    self.spi3 = None
                if not self.sensor_only and os.getenv("EXO_SPI3_GRAPHICS") == "1":
                    try:
                        from exo_render.atlas_stream import AtlasStream
                        self.spi3 = AtlasStream(
                            event[1] if len(event) > 1 else None,
                            on_health=self._on_spi3_health,
                            request_key=self._spi3_want_key.set,
                            on_tx_idle=self.touch_wake.set,
                        )
                    except Exception as exc:
                        logging.warning("ATLAS vector fallback: %s", exc)
                self.connected = True
                self.active = False
                self.sending = False
                self.joy_config_ok = False
                self._new_session()
                self.error = ''
            elif kind == 'spi3_key':
                if self.spi3 and len(event) > 1 and event[1]:
                    self.spi3.set_key(event[1])
            elif kind == 'sent':
                self.sending = False
            elif kind == 'joy_config_ack':
                self.joy_config_ok = bool(event[1])
            elif kind == 'controls_config_ack':
                self.controls_config_ok = bool(event[1])
            elif kind == 'failed':
                self.connected = False
                self.active = self.sending = False
                if self.spi3:
                    self.spi3.set_hud_busy(False)
                if hasattr(getattr(app, "handheld", None), "targets"):
                    app.handheld.press = app.handheld.del_press_start = None
                self._clear_compass()
                self.error = event[1]
            elif kind == 'sensor_ack':
                session, tick, res = event[1], event[2], event[3]
                if self.encoder and session == self.encoder.session:
                    self.confirmed = True
                    self.last_contact = self.clock()
                    try:
                        parts = res.split(',')
                        if len(parts) >= 6:
                            valid_cnt = int(parts[1])
                            age_ms = int(parts[2])
                            x, y, z = int(parts[3]), int(parts[4]), int(parts[5])
                        elif len(parts) >= 5:
                            valid_cnt = int(parts[1])
                            age_ms = 0
                            x, y, z = int(parts[2]), int(parts[3]), int(parts[4])
                        else:
                            valid_cnt = 0
                            age_ms = 999999
                            x, y, z = 0, 0, 0

                        # Require genuinely new sample count and bounded sample age <= 1500ms
                        if (valid_cnt > self.last_backup_sample_count and
                                age_ms <= 1500 and
                                (x or y or z) and self.sensors):
                            self.last_backup_sample_count = valid_cnt
                            with self.compass_lock:
                                has_fast = self.latest_compass is not None
                            if not has_fast:
                                self._ingest_compass_sample((x, y, z), age_ms)
                    except Exception:
                        pass
            elif kind == 'gga':
                if self.active and self.encoder and self.encoder.session == event[1] and self.clock()-event[3] < 2.0:
                    physical = getattr(self.sensors, "physical", None)
                    if physical:
                        physical.feed_nmea((event[2]+"\r\n").encode("ascii"))
            elif kind == 'diagnostic' and event[1] == self.diag_page:
                diag = event[2] if isinstance(event[2], dict) else {}
                if event[1] in (5, 11):
                    app.last_joy_diag = diag
                    samples = getattr(app, "joy_window", [])
                    if all(type(diag.get(k)) is int for k in ("x", "y", "samples")):
                        if not samples or samples[-1][1] != diag["samples"]:
                            samples.append((event[3], diag["samples"], (diag["x"], diag["y"])))
                    app.joy_window = samples[-5:] if diag else []
                else:
                    app.last_gps_diag = diag
                self.dirty = True
            elif kind == 'telemetry':
                self.latest_telemetry = event[1]
                if self.diag_page == 13:
                    app.mag_diag = self.get_magnetometer_telemetry()
                    app.mag_diag_time = time.monotonic()
                    self.dirty = True
                self.last_telemetry_ts = event[2] if len(event) > 2 else time.monotonic()
            elif kind == 'telemetry_err':
                self.telemetry_fail_count += 1
            elif kind == 'nav_lease_ack':
                _, _, l_tgt, l_ttl, _, ack_ts = event
                self.last_tx_target_deg = None if l_ttl == 0 else l_tgt
                self.last_tx_target_ts = ack_ts
                self.last_mcu_accepted_target = None if l_ttl == 0 else l_tgt
                self.last_nav_lease_err = ""
            elif kind == 'nav_lease_err':
                self.nav_lease_fail_count += 1
                self.last_nav_lease_err = event[1]
            elif kind == 'event' and self.encoder:
                _, event_kind, session, frame_id, action, seq, received = event[:7]
                if event_kind in ('touch','action'):
                    delay_ms = round(1000*(self.clock()-received))
                    self.max_input_delay_ms = max(self.max_input_delay_ms, delay_ms)
                    if event_kind == 'touch':
                        self.touch_latencies_ms.append(delay_ms)
                        if len(self.touch_latencies_ms) > 200:
                            self.touch_latencies_ms.pop(0)
                if event_kind == 'ack' and session == self.encoder.session:
                    self.confirmed = True
                    if self.encoder.pending and self.encoder.pending[0] == frame_id and self.last_send:
                        if self.trace_frame_mode in self.frame_modes:
                            self.frame_modes[self.trace_frame_mode] += 1
                        self.frame_latencies_ms.append(round(1000 * (self.clock() - self.last_send), 1))
                        if len(self.frame_latencies_ms) > 100:
                            self.frame_latencies_ms.pop(0)
                    self.encoder.acknowledge(frame_id)
                    self.last_contact = self.clock()
                elif event_kind in ('resync','boot'):
                    if event_kind == 'resync':
                        if action == 'WAITING FOR FRAME':
                            self.confirmed = True
                            continue
                        elif action in ('WAITING FOR FULL', 'FRAME REJECTED', 'CRC MISMATCH', 'CHUNK COUNT MISMATCH'):
                            self.confirmed = True
                            self.encoder.baseline = None
                            self.encoder.pending = None
                            self.dirty = True
                            continue
                    # Do not interrupt an in-flight transaction. Reconnect after
                    # it finishes so old fragments cannot contaminate a session.
                    if event_kind == 'boot' and self.spi3:
                        if hasattr(self.spi3, 'reset_session'):
                            self.spi3.reset_session()
                        self._spi3_want_key.set()
                    self._clear_compass()
                    self.active = False
                    self.dirty = True
                elif event_kind == 'touch' and not self.sensor_only and self.active and session == self.encoder.session and app.handheld:
                    if seq <= self.touch_seq:
                        continue
                    phase,x,y=action.split(',')
                    self.touch_seq=seq
                    if self.diag_page == 12 and getattr(app.handheld, 'touch_wiz_step', 5) < 5:
                        if (phase == 'up' and len(event) == 8 and self.clock()-received < .5
                                and frame_id == self.encoder.acknowledged and not self.encoder.pending
                                and frame_id != getattr(app.handheld, 'captured_frame', None)):
                            app.handheld.captured_frame = frame_id
                            app.last_touch_raw = event[7]
                            app.handheld.activate('touch_wiz_capture')
                            self.dirty = True
                        continue
                    if phase == 'down':
                        self.feedback_center = int(x), int(y)
                    elif phase == 'up' and self.feedback_center and self.touch_points is not None:
                        cx, cy = self.feedback_center
                        # Include the possible one-pixel MCU/host rounding difference.
                        rect = max(0,cx-4), max(0,cy-4), min(320,cx+5), min(240,cy+5)
                        damage = self.encoder.feedback_damage
                        if len(damage) < 8:
                            damage.append(rect)
                        else:
                            damage[:] = [(0,0,320,240)]
                        self.feedback_center = None
                        self.dirty = True
                    pending_fid = self.encoder.pending[0] if self.encoder.pending else None
                    known = self.touch_layouts.get(frame_id)
                    layout = self._touch_layout(app) if self.touch_layouts else None
                    if phase == 'down':
                        self.gesture_layout = known if known is not None else layout
                    if ((phase == 'down' and self.touch_layouts and known is None and frame_id not in (self.encoder.acknowledged, pending_fid)) or
                            (known is not None and known != layout) or
                            (getattr(self,'gesture_layout',None) is not None and self.gesture_layout != layout)):
                        app.handheld.press = app.handheld.del_press_start = None
                        self.touch_frame = None
                        self.dropped_touches += 1
                        continue
                    if phase=='down':
                        self.touch_frame=None
                        app.handheld.press=None
                        if known is not None or frame_id == self.encoder.acknowledged or (pending_fid is not None and frame_id == pending_fid):
                            self.touch_frame=frame_id
                    # Press feedback may already be in flight at release.
                    if (self.clock()-received > .5 or self.touch_frame is None or
                            (frame_id not in (self.touch_frame, self.encoder.acknowledged) and
                             (pending_fid is None or frame_id != pending_fid))):
                        app.handheld.press=None
                        self.touch_frame=None
                        self.dropped_touches += 1
                        continue
                    if app.handheld.layout != app.handheld.context():
                        if self._layout_display is None:
                            from app import HeadlessDisplayAdapter
                            self._layout_display = HeadlessDisplayAdapter()
                        app.render(self._layout_display)
                    target = app.handheld.hit(int(x),int(y))[1] if self.touch_trace else None
                    activated = app.handheld.contact(phase,int(x),int(y),received)
                    if self.touch_trace:
                        self.touch_trace(seq, phase, int(x), int(y), received, self.clock(), activated is True, target)
                    self.dirty=True
                    if phase=='up':
                        self.touch_frame=None
                elif event_kind == 'periph':
                    m_p = re.fullmatch(r'J:(\d+),E:(\d+),F:(\d+)', action)
                    if m_p:
                        self.peripheral_status = {
                            'joy': int(m_p[1]),
                            'enc': int(m_p[2]),
                            'faults': int(m_p[3]),
                        }
                elif event_kind == 'action' and not self.sensor_only:
                    known = self.touch_layouts.get(frame_id)
                    is_encoder = action in ('ENC_CW', 'ENC_CCW', 'ENC_PRESS', 'HOME')
                    if (not self.active or session != self.encoder.session or self.clock()-received > .5
                            or (not is_encoder and self.touch_layouts and (known is None or known[:2] !=
                                (app.handheld.view_number,app.handheld.context())))):
                        self.suppressed_actions += 1
                        continue
                    if action in ('UP','DOWN','LEFT','RIGHT') and any(
                            self.peripheral_status.get(key,0)>=3 for key in ('joy','enc')):
                        # Preserve storm isolation only when the MCU actually reports a fault.
                        self._recent_dir_actions=[t for t in self._recent_dir_actions if received-t<=.25]
                        if len(self._recent_dir_actions)>=6:
                            self.suppressed_actions += 1
                            continue
                        self._recent_dir_actions.append(received)
                    try:
                        line=json.dumps({'v':1,'session':'adapter','seq':seq,'kind':'action',
                                         'body':{'action':action}})
                        self.actions.receive(app,line)
                        self.dirty = True
                    except (ValueError, KeyError):
                        pass
        if self.stop.is_set():
            self._clear_compass()
            self.active = False
            if not self.error: self.error = 'Bridge event queue overflow or stopped'
            return
        if self.connected and not self.active and not self.sending and self.encoder:
            self._new_session()
        if self.active and self.confirmed and self.sensors:
            with self.compass_lock:
                sample, self.latest_compass = self.latest_compass, None
                if sample and sample[0] == self.encoder.session:
                    self.compass_seq = sample[1]
            if sample and sample[0] == self.encoder.session:
                # MCU echoes the host monotonic tick of the last processed record.
                # This bounds transport + mailbox delay without synchronized clocks.
                age_ms = (int(self.clock()*1000) - sample[2]) & 0xffffffff
                received_age = (self.clock() - sample[4]) if len(sample) > 4 else 0.0
                if age_ms <= 1500 and received_age <= 1.5:
                    self.compass_ages_ms.append(age_ms)
                    if len(self.compass_ages_ms) > 200:
                        self.compass_ages_ms.pop(0)
                    self._ingest_compass_sample(sample[3], age_ms)
                else:
                    self.stale_compass_samples += 1
                    self.sensors.disconnect_compass()
        capable = bool(self.spi3 and self.spi3.key and not self.spi3.in_fallback)
        confirmed = bool(self.spi3 and self.spi3.healthy)
        if self.encoder:
            changed = self._spi3_health_changed.is_set()
            if changed:
                self._spi3_health_changed.clear()
            handheld = getattr(app, "handheld", None)
            if not hasattr(handheld,"atlas_gpu_active"):
                handheld = None
            prev_capable = self.encoder.spi3_enabled
            hh_active = getattr(handheld, "atlas_gpu_active", None) if handheld else None
            hh_conf = getattr(handheld, "atlas_gpu_confirmed", None) if handheld else None
            if (changed or prev_capable != capable
                    or (handheld and (hh_active != capable or hh_conf != confirmed))):
                self.encoder.spi3_enabled = capable
                if handheld:
                    handheld.atlas_gpu_active = capable
                    handheld.atlas_gpu_confirmed = confirmed
                if prev_capable != capable and getattr(getattr(app,"current_screen",None),"name",None) in ("ATLAS","ODYSSEY"):
                    self.encoder.baseline = None
                    self.dirty = True
        if self.spi3:
            self.spi3.update(app, self.encoder, self.active and self.confirmed)
        if not self.active or self.sending or not self.encoder:
            if self.spi3:
                self.spi3.set_hud_busy(bool(self.sending or (self.encoder and self.encoder.pending)))
            return
        now = self.clock()
        if self.sensor_only:
            if now-self.last_contact > 4:
                self._clear_compass()
                self._new_session()
            elif now-self.last_send >= .4:
                tick = int(now * 1000) & 0xffffffff
                self._send(('sensor_heartbeat', self.encoder.session, tick))
            return
        need_frame = bool(
            (self.dirty or (self.encoder.baseline and any(op[0]=='a' for op in self.encoder.baseline[1]) and now-self.last_send>=.4))
            and self.confirmed and not self.encoder.pending
        )
        if self.spi3:
            self.spi3.set_hud_busy(bool(need_frame or self.encoder.pending or self.sending))
        if ((self.encoder.pending and now-self.last_send>4) or
                (self.encoder.baseline and now-self.last_contact>4)):
            self._clear_compass()
            self._new_session()
        elif need_frame:
            if self.spi3 and self.spi3.tx_busy():
                return
            packets = self.encoder.frame(app,int(now*1000)&0xffffffff)
            if (not packets and self.touch_layouts and self.encoder.acknowledged in self.touch_layouts
                    and self._touch_layout(app) != self.touch_layouts[self.encoder.acknowledged]):
                # Identical pixels can acquire different actions (e.g. revisiting a view).
                self.encoder.baseline = None
                packets = self.encoder.frame(app,int(now*1000)&0xffffffff)
            if packets:
                if not self._send(packets):
                    # No packet entered the worker queue. Retry a FULL snapshot.
                    self.encoder.seq -= len(packets)
                    self.encoder.pending = None
                    self.encoder.baseline = None
                    self.dirty = True
                    return
                if self.touch_trace or self.ui_metrics:
                    self.trace_frame_mode = json.loads(packets[0])["body"]["mode"]
                if hasattr(getattr(app, "handheld", None), "targets"):
                    self.touch_layouts[self.encoder.pending[0]] = self._touch_layout(app)
                    if len(self.touch_layouts)>4:
                        del self.touch_layouts[next(iter(self.touch_layouts))]
            else:
                if self.spi3:
                    self.spi3.set_hud_busy(bool(self.encoder.pending or self.sending))
            self.dirty = False
        elif self.encoder.baseline and not self.encoder.pending and now-self.last_send>=0.4:
            self._send([self.encoder.ping(int(now*1000)&0xffffffff)])
        elif self.spi3 and not self.encoder.pending and not self.sending:
            self.spi3.set_hud_busy(False)

        if (self.nav_lease_sync and self.confirmed and self.encoder.baseline
                and self.encoder.baseline[0] == 'NAVIGATION'
                and any(op[0] == 'a' for op in self.encoder.baseline[1])
                and hasattr(app, 'navigation_state') and hasattr(app, 'waypoint_mgr')):
            try:
                state = app.navigation_state()
                sol = state.to_destination(app.waypoint_mgr.get_active_waypoint())
                if sol.status.name == 'OK' and sol.turn_angle_deg is not None:
                    tgt = round(sol.turn_angle_deg % 360.0, 1)
                    if (now - self._last_nav_lease_sent_at >= 0.12 and
                            (self._last_nav_lease_target is None
                             or abs((tgt - self._last_nav_lease_target + 180.0) % 360.0 - 180.0) >= 0.5
                             or now - self._last_nav_lease_sent_at >= 1.0)):
                        self.send_nav_lease(tgt, 2500)
                elif self._last_nav_lease_target is not None:
                    self.send_nav_lease(0.0, 0)
            except Exception:
                pass

    @staticmethod
    def _touch_layout(app):
        handheld = app.handheld
        return handheld.view_number, handheld.context(), tuple(handheld.targets)

    def get_magnetometer_telemetry(self):
        if not self.latest_telemetry:
            return None
        if isinstance(self.latest_telemetry, dict):
            return self.latest_telemetry
        try:
            return json.loads(self.latest_telemetry)
        except Exception:
            return self.latest_telemetry

    def close(self):
        self.stop.set()
        self._clear_compass()
        self.thread.join(timeout=3)
        if self.spi3:
            self.spi3.close()
