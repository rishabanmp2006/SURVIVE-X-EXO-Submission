"""Shared Position Integrity Engine for Navigation, Radar, Ghost Mode, Mission Control, and AEGIS.

Enforces freshness, coordinate range, timestamp ordering, reported accuracy, and
operating-mode movement plausibility at the decision boundary. Never silently
converts a cached last-known position into an active steering position.
"""
from dataclasses import dataclass
from enum import Enum
import math
import time
from typing import Optional

import navigation as nav


class PositionState(str, Enum):
    VALID = "VALID"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"
    REJECTED = "REJECTED"
    RECOVERING = "RECOVERING"


# Operating-mode plausibility and accuracy thresholds (explicitly documented):
# - Analog EVA / Rover (`LIVE_GNSS`, `PHONE`): max_speed_mps = 15.0 m/s (54 km/h),
#   which accommodates walking, running, and analog rover speeds while catching
#   multi-hundred-metre or multi-degree GNSS jumps immediately.
# - Stationary jitter floor: max(25.0 m, 3 * reported accuracy_m) prevents normal
#   multipath/HDOP wander from triggering false jump rejections.
# - Staleness limit: 10.0 s matches GPSReading.validate() watchdog semantics.
DEFAULT_MAX_STALENESS_SEC = 10.0
DEFAULT_MAX_ACCURACY_M = 30.0
DEGRADED_ACCURACY_M = 15.0
DEFAULT_MAX_HDOP = 5.0
ANALOG_MAX_SPEED_MPS = 15.0
MIN_JITTER_FLOOR_M = 25.0
RECOVERY_CONFIRM_FIXES = 2


@dataclass(frozen=True)
class PositionReport:
    state: PositionState
    current_position: Optional[dict]
    last_reliable: Optional[dict]
    age_sec: Optional[float]
    uncertainty_m: Optional[float]
    source: str
    provenance: str
    body: str
    is_simulated: bool
    guidance_allowed: bool
    reason: str
    rejection_count: int = 0
    quarantine_count: int = 0
    last_rejected: Optional[dict] = None
    source_detail: str = ""

    def to_dict(self) -> dict:
        return {
            "state": self.state.value,
            "current_position": self.current_position,
            "last_reliable": self.last_reliable,
            "timestamp": float(self.current_position["timestamp"]) if self.current_position else None,
            "age_sec": round(self.age_sec, 3) if self.age_sec is not None else None,
            "uncertainty_m": round(self.uncertainty_m, 2) if self.uncertainty_m is not None else None,
            "source": self.source,
            "source_detail": self.source_detail,
            "provenance": self.provenance,
            "body": self.body,
            "is_simulated": self.is_simulated,
            "guidance_allowed": self.guidance_allowed,
            "reason": self.reason,
            "rejection_count": self.rejection_count,
            "quarantine_count": self.quarantine_count,
            "last_rejected": self.last_rejected,
        }


def _reading_to_dict(gps: nav.GPSReading, provenance: str, source_name: Optional[str] = None) -> dict:
    return {
        "name": "Current position",
        "lat": float(gps.lat),
        "lon": float(gps.lon),
        "altitude_m": gps.altitude_m,
        "timestamp": float(gps.timestamp),
        "at": float(gps.timestamp),
        "accuracy_m": gps.accuracy_m,
        "hdop": gps.hdop,
        "satellites": gps.satellites,
        "source": source_name or (gps.sensor_mode.value if isinstance(gps.sensor_mode, nav.SensorMode) else str(gps.sensor_mode)),
        "provenance": provenance,
        "body": "Earth",
        "category": "Position",
    }


def _effective_uncertainty(gps: nav.GPSReading) -> Optional[float]:
    if nav.finite_number(gps.accuracy_m) and gps.accuracy_m > 0:
        return float(gps.accuracy_m)
    if nav.finite_number(gps.hdop) and gps.hdop > 0:
        return round(float(gps.hdop) * 5.0, 2)
    return None


def _is_plausible_step(
    prev: dict,
    cand_lat: float,
    cand_lon: float,
    cand_ts: float,
    cand_acc: Optional[float],
    max_speed_mps: float,
) -> tuple[bool, str, float, float]:
    dt = cand_ts - float(prev["timestamp"])
    dist_m = nav.haversine_distance_m(prev["lat"], prev["lon"], cand_lat, cand_lon)
    if dt < 0:
        return False, f"Out-of-order timestamp (dt={dt:.3f}s)", dist_m, dt
    if dt == 0:
        if dist_m > 0.5:
            return False, f"Duplicate timestamp with {dist_m:.1f}m offset", dist_m, dt
        return True, "Duplicate timestamp matches position", dist_m, dt
    prev_acc = prev.get("accuracy_m") or 0.0
    acc_term = max(float(cand_acc or 0.0), float(prev_acc), 0.0)
    allowed_m = max(MIN_JITTER_FLOOR_M, 3.0 * acc_term) + max_speed_mps * dt
    if dist_m > allowed_m:
        speed = dist_m / dt
        return (
            False,
            f"Implausible jump: {dist_m:,.1f}m in {dt:.2f}s ({speed:,.1f}m/s > limit {allowed_m:,.1f}m)",
            dist_m,
            dt,
        )
    return True, "Plausible movement", dist_m, dt


class PositionIntegrityEngine:
    """Deterministic position integrity state machine with quarantine and recovery."""

    def __init__(
        self,
        max_staleness_sec: float = DEFAULT_MAX_STALENESS_SEC,
        max_accuracy_m: float = DEFAULT_MAX_ACCURACY_M,
        degraded_accuracy_m: float = DEGRADED_ACCURACY_M,
        max_hdop: float = DEFAULT_MAX_HDOP,
        max_speed_mps: float = ANALOG_MAX_SPEED_MPS,
    ):
        self.max_staleness_sec = max_staleness_sec
        self.max_accuracy_m = max_accuracy_m
        self.degraded_accuracy_m = degraded_accuracy_m
        self.max_hdop = max_hdop
        self.max_speed_mps = max_speed_mps

        self._last_mode: Optional[nav.SensorMode] = None
        self._last_provider: Optional[str] = None
        self._last_reliable: Optional[dict] = None
        self._quarantine_candidate: Optional[dict] = None
        self._quarantine_streak: int = 0
        self._rejection_count: int = 0
        self._last_rejected: Optional[dict] = None
        self._last_seen_ts: Optional[float] = None
        self._in_recovery: bool = False
        self._current_source_detail: str = ""

    def reset(self):
        self._last_reliable = None
        self._quarantine_candidate = None
        self._quarantine_streak = 0
        self._last_seen_ts = None
        self._in_recovery = False

    @staticmethod
    def _format_source_detail(mode: nav.SensorMode, provider_status: Optional[str]) -> str:
        if mode == nav.SensorMode.SIMULATED:
            return "Simulated"
        if mode == nav.SensorMode.MANUAL:
            return "Manual"
        if provider_status == "wireless_fused":
            return "Mobile Fused Location (Non-GNSS)"
        if provider_status == "wireless" or mode == nav.SensorMode.PHONE:
            return "Mobile GNSS (Phone)"
        if provider_status == "physical":
            return "Physical GPS (NEO-6M)"
        if provider_status == "none":
            return "GPS Unavailable"
        return mode.value

    def evaluate(
        self,
        gps: Optional[nav.GPSReading],
        *,
        current_time: Optional[float] = None,
        provider_status: Optional[str] = None,
    ) -> PositionReport:
        now = time.time() if current_time is None else float(current_time)

        if gps is None or not isinstance(gps.sensor_mode, nav.SensorMode):
            self._current_source_detail = ""
            return self._unavailable(now, "UNKNOWN", "NONE", "No GPS source configured", False)

        mode = gps.sensor_mode
        is_sim = mode in (nav.SensorMode.SIMULATED, nav.SensorMode.MANUAL)
        prov_str = str(gps.provenance or "")
        is_fused = (provider_status == "wireless_fused") or prov_str.startswith("MOBILE_FUSED")
        is_phone_gnss = (
            (not is_fused)
            and (
                provider_status == "wireless"
                or mode == nav.SensorMode.PHONE
                or prov_str in ("NATIVE_GNGGA", "RECONSTRUCTED_GPGGA", "MOBILE_TCP_GPS")
            )
        )
        provenance = gps.provenance or (
            "SIMULATOR" if mode == nav.SensorMode.SIMULATED
            else "OPERATOR_MANUAL" if mode == nav.SensorMode.MANUAL
            else "MOBILE_FUSED" if is_fused
            else "MOBILE_TCP_GPS" if is_phone_gnss
            else "NEO6M_UART_NMEA" if provider_status == "physical"
            else "GNSS_NMEA"
        )
        source_name = (
            "SIMULATED" if mode == nav.SensorMode.SIMULATED
            else "MANUAL" if mode == nav.SensorMode.MANUAL
            else "PHONE_FUSED" if is_fused
            else "PHONE_GNSS" if is_phone_gnss
            else "PHYSICAL_GNSS" if provider_status == "physical"
            else mode.value
        )
        self._current_source_detail = self._format_source_detail(mode, "wireless_fused" if is_fused else provider_status)

        # Switching between simulated/manual/live or between distinct hardware/fused providers
        # resets continuity cleanly without misclassifying provider changes as jumps.
        if self._last_mode is not None and self._last_mode != mode:
            self.reset()
            self._last_provider = None
        distinct_providers = ("physical", "wireless", "wireless_fused")
        cur_prov = "wireless_fused" if is_fused else provider_status
        if (cur_prov in distinct_providers
                and self._last_provider in distinct_providers
                and self._last_provider != cur_prov):
            self.reset()
        self._last_mode = mode
        if cur_prov in distinct_providers:
            self._last_provider = cur_prov

        if gps.has_fix is not True:
            self._quarantine_candidate = None
            self._quarantine_streak = 0
            if self._last_reliable is not None and mode != nav.SensorMode.MANUAL:
                age = max(0.0, now - float(self._last_reliable["timestamp"]))
                return PositionReport(
                    state=PositionState.UNAVAILABLE if age > self.max_staleness_sec * 3 else PositionState.STALE,
                    current_position=None,
                    last_reliable=dict(self._last_reliable),
                    age_sec=age,
                    uncertainty_m=self._last_reliable.get("accuracy_m"),
                    source=source_name,
                    provenance=provenance,
                    body="Earth",
                    is_simulated=is_sim,
                    guidance_allowed=False,
                    reason="Signal lost; live guidance suppressed (last reliable position retained)",
                    rejection_count=self._rejection_count,
                    quarantine_count=self._quarantine_streak,
                    last_rejected=self._last_rejected,
                    source_detail=self._current_source_detail,
                )
            return self._unavailable(now, source_name, provenance, "No active position fix", is_sim)

        valid_coord, coord_err = nav.validate_wgs84(gps.lat, gps.lon)
        if not valid_coord:
            return self._reject(
                now, source_name, provenance, is_sim,
                f"Coordinate range error: {coord_err}",
                {"lat": gps.lat, "lon": gps.lon, "timestamp": gps.timestamp, "reason": coord_err},
            )

        if not nav.finite_number(gps.timestamp) or gps.timestamp <= 0:
            return self._reject(
                now, source_name, provenance, is_sim,
                "Invalid observation timestamp",
                {"lat": gps.lat, "lon": gps.lon, "timestamp": gps.timestamp, "reason": "invalid_timestamp"},
            )

        age = now - float(gps.timestamp)
        if age < -1.0:
            return self._reject(
                now, source_name, provenance, is_sim,
                f"Future timestamp rejected ({-age:.2f}s ahead)",
                {"lat": gps.lat, "lon": gps.lon, "timestamp": gps.timestamp, "reason": "future_timestamp"},
            )

        uncertainty = _effective_uncertainty(gps)
        if age > self.max_staleness_sec:
            if self._last_reliable is None:
                self._last_reliable = _reading_to_dict(gps, provenance)
            self._in_recovery = True
            return PositionReport(
                state=PositionState.STALE,
                current_position=None,
                last_reliable=dict(self._last_reliable),
                age_sec=max(0.0, age),
                uncertainty_m=uncertainty,
                source=source_name,
                provenance=provenance,
                body="Earth",
                is_simulated=is_sim,
                guidance_allowed=False,
                reason=f"Position stale ({age:.1f}s > {self.max_staleness_sec:.0f}s)",
                rejection_count=self._rejection_count,
                quarantine_count=self._quarantine_streak,
                last_rejected=self._last_rejected,
                source_detail=self._current_source_detail,
            )

        if is_fused and (not nav.finite_number(gps.accuracy_m) or gps.accuracy_m <= 0):
            return self._reject(
                now, source_name, provenance, is_sim,
                "Fused location requires finite reported accuracy",
                {"lat": gps.lat, "lon": gps.lon, "timestamp": gps.timestamp, "reason": "missing_accuracy"},
            )
        if nav.finite_number(gps.accuracy_m) and gps.accuracy_m < 0:
            return self._reject(
                now, source_name, provenance, is_sim,
                f"Invalid negative accuracy {gps.accuracy_m:.1f}m",
                {"lat": gps.lat, "lon": gps.lon, "timestamp": gps.timestamp, "accuracy_m": gps.accuracy_m, "reason": "invalid_accuracy"},
            )
        if nav.finite_number(gps.accuracy_m) and gps.accuracy_m > self.max_accuracy_m:
            return self._reject(
                now, source_name, provenance, is_sim,
                f"Reported accuracy {gps.accuracy_m:.1f}m exceeds {self.max_accuracy_m:.0f}m limit",
                {"lat": gps.lat, "lon": gps.lon, "timestamp": gps.timestamp, "accuracy_m": gps.accuracy_m, "reason": "poor_accuracy"},
            )
        if nav.finite_number(gps.hdop) and gps.hdop > self.max_hdop:
            return self._reject(
                now, source_name, provenance, is_sim,
                f"HDOP {gps.hdop:.1f} exceeds {self.max_hdop:.1f} limit",
                {"lat": gps.lat, "lon": gps.lon, "timestamp": gps.timestamp, "hdop": gps.hdop, "reason": "poor_hdop"},
            )

        cand = _reading_to_dict(gps, provenance, source_name)
        cand_ts = float(gps.timestamp)

        # Duplicate / out-of-order check when an existing reliable fix is present
        if mode != nav.SensorMode.MANUAL and self._last_reliable is not None:
            ok, msg, dist_m, dt = _is_plausible_step(
                self._last_reliable, cand["lat"], cand["lon"], cand_ts, uncertainty, self.max_speed_mps
            )
            if not ok:
                # If we were already recovering/quarantining a candidate, check whether THIS
                # new fix confirms the quarantined candidate cleanly (2-fix reacquisition).
                if self._quarantine_candidate is not None:
                    q_ok, q_msg, _, q_dt = _is_plausible_step(
                        self._quarantine_candidate, cand["lat"], cand["lon"], cand_ts, uncertainty, self.max_speed_mps
                    )
                    if q_ok and q_dt > 0:
                        self._quarantine_streak += 1
                        if self._quarantine_streak >= RECOVERY_CONFIRM_FIXES:
                            self._last_reliable = cand
                            self._quarantine_candidate = None
                            self._quarantine_streak = 0
                            self._in_recovery = False
                            return self._accept_report(cand, now, source_name, provenance, is_sim, uncertainty, "Recovered via consistent observations")
                        self._quarantine_candidate = cand
                        return self._recovering(now, source_name, provenance, is_sim, uncertainty, "Reacquiring consistent position fix")
                # Quarantine this suspicious fix & mark REJECTED (first strike) or RECOVERING
                self._quarantine_candidate = cand
                self._quarantine_streak = 1
                self._in_recovery = True
                return self._reject(
                    now, source_name, provenance, is_sim,
                    msg,
                    {
                        "lat": cand["lat"],
                        "lon": cand["lon"],
                        "timestamp": cand_ts,
                        "distance_m": round(dist_m, 2),
                        "dt_s": round(dt, 3),
                        "reason": "implausible_jump_or_order",
                    },
                )

            # Consistent with last_reliable! Clear any prior quarantine.
            if self._in_recovery and dt > 0:
                self._quarantine_candidate = None
                self._quarantine_streak = 0
                self._in_recovery = False

        # Accept fix (either VALID or DEGRADED)
        self._last_reliable = cand
        self._last_seen_ts = cand_ts
        self._quarantine_candidate = None
        self._quarantine_streak = 0
        self._in_recovery = False
        return self._accept_report(cand, now, source_name, provenance, is_sim, uncertainty, "Verified position fix")

    def _accept_report(self, cand, now, source_name, provenance, is_sim, uncertainty, reason) -> PositionReport:
        age = max(0.0, now - float(cand["timestamp"]))
        degraded = (
            (uncertainty is None and not is_sim)
            or (uncertainty is not None and uncertainty > self.degraded_accuracy_m)
        )
        state = PositionState.DEGRADED if degraded else PositionState.VALID
        detail = reason
        if degraded:
            detail = (
                "Position accuracy unverified (degraded)"
                if uncertainty is None
                else f"Degraded accuracy (±{uncertainty:.1f}m > {self.degraded_accuracy_m:.0f}m)"
            )
        return PositionReport(
            state=state,
            current_position=dict(cand),
            last_reliable=dict(cand),
            age_sec=age,
            uncertainty_m=uncertainty,
            source=source_name,
            provenance=provenance,
            body="Earth",
            is_simulated=is_sim,
            guidance_allowed=True,
            reason=detail,
            rejection_count=self._rejection_count,
            quarantine_count=self._quarantine_streak,
            last_rejected=self._last_rejected,
            source_detail=self._current_source_detail,
        )

    def _reject(self, now, source_name, provenance, is_sim, reason, rej_info) -> PositionReport:
        self._rejection_count += 1
        self._last_rejected = dict(rej_info)
        age = max(0.0, now - float(self._last_reliable["timestamp"])) if self._last_reliable else None
        return PositionReport(
            state=PositionState.REJECTED,
            current_position=None,
            last_reliable=dict(self._last_reliable) if self._last_reliable else None,
            age_sec=age,
            uncertainty_m=self._last_reliable.get("accuracy_m") if self._last_reliable else None,
            source=source_name,
            provenance=provenance,
            body="Earth",
            is_simulated=is_sim,
            guidance_allowed=False,
            reason=reason,
            rejection_count=self._rejection_count,
            quarantine_count=self._quarantine_streak,
            last_rejected=dict(self._last_rejected),
            source_detail=self._current_source_detail,
        )

    def _recovering(self, now, source_name, provenance, is_sim, uncertainty, reason) -> PositionReport:
        age = max(0.0, now - float(self._last_reliable["timestamp"])) if self._last_reliable else None
        return PositionReport(
            state=PositionState.RECOVERING,
            current_position=None,
            last_reliable=dict(self._last_reliable) if self._last_reliable else None,
            age_sec=age,
            uncertainty_m=uncertainty,
            source=source_name,
            provenance=provenance,
            body="Earth",
            is_simulated=is_sim,
            guidance_allowed=False,
            reason=reason,
            rejection_count=self._rejection_count,
            quarantine_count=self._quarantine_streak,
            last_rejected=self._last_rejected,
            source_detail=self._current_source_detail,
        )

    def _unavailable(self, now, source_name, provenance, reason, is_sim) -> PositionReport:
        age = max(0.0, now - float(self._last_reliable["timestamp"])) if self._last_reliable else None
        return PositionReport(
            state=PositionState.UNAVAILABLE,
            current_position=None,
            last_reliable=dict(self._last_reliable) if self._last_reliable else None,
            age_sec=age,
            uncertainty_m=self._last_reliable.get("accuracy_m") if self._last_reliable else None,
            source=source_name,
            provenance=provenance,
            body="Earth",
            is_simulated=is_sim,
            guidance_allowed=False,
            reason=reason,
            rejection_count=self._rejection_count,
            quarantine_count=self._quarantine_streak,
            last_rejected=self._last_rejected,
            source_detail=self._current_source_detail,
        )
