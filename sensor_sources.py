"""Independent GNSS receiver stores and deterministic physical-first selection."""
import threading
import time
import navigation as nav
from hardware_sensors import LiveSensors


class SensorSources:
    def __init__(self, clock=time.time, monotonic=time.monotonic, max_age=3.0, fused_max_age=10.0):
        self.clock, self.monotonic, self.max_age = clock, monotonic, max_age
        self.fused_max_age = fused_max_age
        self.physical = LiveSensors(clock=clock, monotonic=monotonic)
        self.wireless = LiveSensors(clock=clock, monotonic=monotonic)
        self.lock = threading.RLock()
        self.selected = None
        self.generation = 0

    def _valid_candidate(self, reading, max_age):
        now_wall = self.clock()
        if reading is None or not reading.has_fix:
            return False
        if not nav.finite_number(reading.timestamp):
            return False
        skew = now_wall - float(reading.timestamp)
        # Allow <=1.0s phone/host NTP skew consistently with PositionIntegrityEngine,
        # while still rejecting >1.0s future timestamps and >max_age stale timestamps.
        check_now = float(reading.timestamp) if -1.0 <= skew < 0.0 else now_wall
        return reading.validate(current_time=check_now, max_staleness_sec=max_age)[0]

    def gps(self):
        with self.lock:
            selected = None
            reading = None
            # Mobile-first selection: Phone GNSS -> Phone Fused -> Optional Physical NEO-6M
            w_cand = self.wireless.gps()
            if (self._valid_candidate(w_cand, self.max_age)
                    and self.wireless._receiver_monotonic is not None
                    and 0 <= self.monotonic() - self.wireless._receiver_monotonic <= self.max_age):
                selected, reading = "wireless", w_cand
            elif hasattr(self.wireless, "fused"):
                f_cand = self.wireless.fused()
                f_mono = getattr(self.wireless, "_fused_monotonic", None)
                if (f_cand is not None
                        and self._valid_candidate(f_cand, self.fused_max_age)
                        and f_mono is not None
                        and 0 <= self.monotonic() - f_mono <= self.fused_max_age):
                    selected, reading = "wireless_fused", f_cand
            if selected is None:
                p_cand = self.physical.gps()
                if (self._valid_candidate(p_cand, self.max_age)
                        and self.physical._receiver_monotonic is not None
                        and 0 <= self.monotonic() - self.physical._receiver_monotonic <= self.max_age):
                    selected, reading = "physical", p_cand
            if selected != self.selected:
                self.selected = selected
                self.generation += 1
            return reading or nav.GPSReading(0, 0, timestamp=0, has_fix=False,
                                             sensor_mode=nav.SensorMode.LIVE_GNSS)

    @property
    def gnss_state(self):
        self.gps()
        if self.selected == "wireless_fused":
            return getattr(self.wireless, "fused_state", "valid")
        return getattr(self, self.selected).gnss_state if self.selected else "disconnected"

    def active_source_label(self) -> str:
        """Human-readable name of the active source: Mobile GNSS > Mobile Fused > Optional Physical."""
        self.gps()
        if self.selected == "wireless":
            return "Mobile GNSS (Phone)"
        if self.selected == "wireless_fused":
            return "Mobile Fused Location (Non-GNSS)"
        if self.selected == "physical":
            return "Physical GPS (NEO-6M)"
        return "Live GNSS (No Fix)"

    def diagnostics(self):
        curr_gps = self.gps()
        now_mono = self.monotonic()

        def source_info(s):
            g = s.gps()
            age = (now_mono - s._receiver_monotonic) if s._receiver_monotonic is not None else None
            return {
                "state": s.gnss_state,
                "has_fix": g.has_fix,
                "lat": round(g.lat, 6) if g.has_fix else None,
                "lon": round(g.lon, 6) if g.has_fix else None,
                "satellites": g.satellites,
                "hdop": g.hdop,
                "accuracy_m": g.accuracy_m,
                "provenance": getattr(g, 'provenance', None),
                "age_s": round(age, 2) if age is not None else None,
            }

        def fused_info(s):
            fg = s.fused() if hasattr(s, "fused") else None
            fmono = getattr(s, "_fused_monotonic", None)
            age = (now_mono - fmono) if fmono is not None else None
            return {
                "state": getattr(s, "fused_state", "disconnected"),
                "has_fix": bool(fg and fg.has_fix),
                "lat": round(fg.lat, 6) if (fg and fg.has_fix) else None,
                "lon": round(fg.lon, 6) if (fg and fg.has_fix) else None,
                "accuracy_m": fg.accuracy_m if fg else None,
                "provenance": getattr(fg, "provenance", None) if fg else None,
                "age_s": round(age, 2) if age is not None else None,
            }

        comp = self.compass()
        return {
            "selected": self.selected,
            "active_label": self.active_source_label(),
            "generation": self.generation,
            "has_fix": curr_gps.has_fix,
            "physical": source_info(self.physical),
            "wireless": source_info(self.wireless),
            "wireless_fused": fused_info(self.wireless),
            "compass": {
                "present": comp is not None,
                "calibrated": comp.is_calibrated if comp else False,
                "heading_deg": round(comp.magnetic_heading_deg, 1) if comp else None,
            },
        }

    def compass(self):
        return self.physical.compass()

    def compass_age_ms(self):
        return self.physical.compass_age_ms()

    def compass_status(self):
        return self.physical.compass_status()

    def compass_sample(self, *args, **kwargs):
        return self.physical.compass_sample(*args, **kwargs)

    def disconnect_compass(self):
        return self.physical.disconnect_compass()
