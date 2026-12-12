"""Planetary spherical geodesy engine (Moon default R=1,737.4 km; configurable for Mars)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

EARTH_MEAN_RADIUS_M = 6_371_008.8
LUNAR_MEAN_RADIUS_M = 1_737_400.0
MARS_MEAN_RADIUS_M = 3_389_500.0

CARDINAL_8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
CARDINAL_16 = (
    "N", "NNE", "NE", "ENE",
    "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW",
    "W", "WNW", "NW", "NNW",
)


@dataclass(frozen=True)
class PlanetaryBody:
    name: Literal["MOON", "MARS", "EARTH"]
    radius_m: float
    crs_name: str
    lon_convention: str = "signed [-180, +180] East-positive"


MOON_BODY = PlanetaryBody(
    name="MOON",
    radius_m=LUNAR_MEAN_RADIUS_M,
    crs_name="Moon_2000_IAU_IAG_Mean_Sphere",
)
MARS_BODY = PlanetaryBody(
    name="MARS",
    radius_m=MARS_MEAN_RADIUS_M,
    crs_name="Mars_2000_IAU_IAG_Mean_Sphere",
)


def is_finite_number(val: object) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(float(val))


def normalize_lon_signed(lon_deg: float, *, preserve_pos180: bool = False) -> float:
    """Normalize any finite longitude into [-180.0, 180.0] (default [-180, 180))."""
    if not is_finite_number(lon_deg):
        raise ValueError(f"Longitude must be finite; got {lon_deg!r}")
    val = float(lon_deg)
    if preserve_pos180 and abs(val - 180.0) <= 1e-12:
        return 180.0
    wrapped = (val + 180.0) % 360.0 - 180.0
    return 0.0 if abs(wrapped) < 1e-15 else wrapped


def lon_signed_to_0_360(lon_deg: float) -> float:
    """Convert signed East-positive longitude [-180, 180] to IAU [0, 360)."""
    if not is_finite_number(lon_deg):
        raise ValueError(f"Longitude must be finite; got {lon_deg!r}")
    res = float(lon_deg) % 360.0
    return 0.0 if res >= 360.0 - 1e-15 else res


def normalize_heading_deg(heading_deg: float) -> float:
    """Normalize heading/bearing into [0.0, 360.0)."""
    if not is_finite_number(heading_deg):
        raise ValueError(f"Heading must be finite; got {heading_deg!r}")
    res = float(heading_deg) % 360.0
    return 0.0 if res >= 360.0 - 1e-12 or abs(res) < 1e-12 else res


def validate_coordinates(lat: object, lon: object, *, allow_0_360: bool = False) -> tuple[bool, str]:
    """Validate finite numeric latitude [-90, 90] and longitude."""
    if not is_finite_number(lat) or not is_finite_number(lon):
        return False, "Latitude and longitude must be finite real numbers."
    lat_f = float(lat)  # type: ignore[arg-type]
    lon_f = float(lon)  # type: ignore[arg-type]
    if not -90.0 <= lat_f <= 90.0:
        return False, f"Latitude {lat_f} out of valid range [-90, +90]."
    if allow_0_360:
        if not -180.0 <= lon_f <= 360.0:
            return False, f"Longitude {lon_f} out of valid range [-180, +360]."
    elif not -180.0 <= lon_f <= 180.0:
        return False, f"Longitude {lon_f} out of valid range [-180, +180]."
    return True, "OK"


def angular_separation_rad(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Numerically stable spherical central angle via Vincenty atan2 formula [0, pi]."""
    ok1, e1 = validate_coordinates(lat1, lon1, allow_0_360=True)
    if not ok1:
        raise ValueError(f"Invalid origin coordinate: {e1}")
    ok2, e2 = validate_coordinates(lat2, lon2, allow_0_360=True)
    if not ok2:
        raise ValueError(f"Invalid destination coordinate: {e2}")

    if lat1 == lat2 and normalize_lon_signed(lon1) == normalize_lon_signed(lon2):
        return 0.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlon = math.radians(normalize_lon_signed(lon2 - lon1))
    sphi1, cphi1 = math.sin(phi1), math.cos(phi1)
    sphi2, cphi2 = math.sin(phi2), math.cos(phi2)
    sdlon, cdlon = math.sin(dlon), math.cos(dlon)

    num = math.hypot(cphi2 * sdlon, cphi1 * sphi2 - sphi1 * cphi2 * cdlon)
    den = sphi1 * sphi2 + cphi1 * cphi2 * cdlon
    return math.atan2(num, den)


def surface_distance_m(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    *,
    body: PlanetaryBody = MOON_BODY,
) -> float:
    """Spherical great-circle surface arc distance (metres) on specified planetary body."""
    return body.radius_m * angular_separation_rad(lat1, lon1, lat2, lon2)


def chord_distance_m(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    *,
    body: PlanetaryBody = MOON_BODY,
) -> float:
    """Straight-line 3D Euclidean chord distance through the planetary sphere (NOT surface arc)."""
    sigma = angular_separation_rad(lat1, lon1, lat2, lon2)
    return 2.0 * body.radius_m * math.sin(sigma / 2.0)


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float | None:
    """Compute initial forward azimuth [0, 360) deg, or None when mathematically undefined.

    Bearing is undefined when origin and destination coincide, are antipodal
    (infinitely many great circles), or both lie at the same pole.
    At exact North Pole (+90) toward any non-pole destination, true bearing is due South (180°);
    at exact South Pole (-90) toward any non-pole destination, true bearing is due North (0°).
    """
    sigma = angular_separation_rad(lat1, lon1, lat2, lon2)
    if sigma < 1e-12:
        return None
    if abs(sigma - math.pi) < 1e-9:
        # Exactly or nearly antipodal: great-circle azimuth is non-unique
        return None

    lat1_f = float(lat1)
    lat2_f = float(lat2)
    if abs(lat1_f - 90.0) < 1e-11 and abs(lat2_f - 90.0) > 1e-9:
        return 180.0
    if abs(lat1_f + 90.0) < 1e-11 and abs(lat2_f + 90.0) > 1e-9:
        return 0.0

    phi1 = math.radians(lat1_f)
    phi2 = math.radians(lat2_f)
    dlon = math.radians(normalize_lon_signed(lon2 - lon1))
    y = math.sin(dlon) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlon)
    if abs(x) < 1e-15 and abs(y) < 1e-15:
        return None
    return normalize_heading_deg(math.degrees(math.atan2(y, x)))


def final_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float | None:
    """Compute final arrival azimuth along the great circle [0, 360), or None if undefined."""
    rev = initial_bearing_deg(lat2, lon2, lat1, lon1)
    if rev is None:
        return None
    return normalize_heading_deg(rev + 180.0)


def destination_point(
    lat: float,
    lon: float,
    bearing_deg: float,
    distance_m: float,
    *,
    body: PlanetaryBody = MOON_BODY,
) -> tuple[float, float]:
    """Advance from (lat, lon) along initial azimuth for arc distance_m on spherical body."""
    ok, err = validate_coordinates(lat, lon, allow_0_360=True)
    if not ok:
        raise ValueError(err)
    if not is_finite_number(bearing_deg) or not is_finite_number(distance_m):
        raise ValueError("Bearing and distance must be finite numbers.")
    if distance_m < 0:
        raise ValueError("Distance cannot be negative.")
    if distance_m == 0:
        return float(lat), normalize_lon_signed(float(lon))

    phi1 = math.radians(lat)
    lam1 = math.radians(normalize_lon_signed(lon))
    theta = math.radians(normalize_heading_deg(bearing_deg))
    delta = distance_m / body.radius_m

    sin_phi1, cos_phi1 = math.sin(phi1), math.cos(phi1)
    sin_delta, cos_delta = math.sin(delta), math.cos(delta)

    sin_phi2 = sin_phi1 * cos_delta + cos_phi1 * sin_delta * math.cos(theta)
    sin_phi2 = max(-1.0, min(1.0, sin_phi2))
    phi2 = math.asin(sin_phi2)

    y = math.sin(theta) * sin_delta * cos_phi1
    x = cos_delta - sin_phi1 * sin_phi2
    lam2 = lam1 + math.atan2(y, x)

    lat2 = max(-90.0, min(90.0, math.degrees(phi2)))
    lon2 = normalize_lon_signed(math.degrees(lam2))
    return lat2, lon2


def relative_turn_angle_deg(target_bearing_deg: float, heading_deg: float) -> float:
    """Shortest signed turn angle in [-180.0, +180.0) (+ right / - left)."""
    diff = (normalize_heading_deg(target_bearing_deg) - normalize_heading_deg(heading_deg)) % 360.0
    if diff >= 180.0:
        diff -= 360.0
    return diff


def turn_angle_to_sector(turn_deg: float) -> tuple[str, str]:
    ahead = (turn_deg + 360.0) % 360.0
    idx = int((ahead + 22.5) // 45.0) % 8
    arrows = ("^", "/>", "->", "\\v", "v", "</", "<-", "\\^")
    labels = ("AHEAD", "RIGHT-AHEAD", "RIGHT", "RIGHT-REAR", "BEHIND", "LEFT-REAR", "LEFT", "LEFT-AHEAD")
    return arrows[idx], labels[idx]


def bearing_to_cardinal(bearing_deg: float | None, *, sixteen: bool = False) -> str | None:
    if bearing_deg is None:
        return None
    norm = normalize_heading_deg(bearing_deg)
    if sixteen:
        return CARDINAL_16[int((norm + 11.25) // 22.5) % 16]
    return CARDINAL_8[int((norm + 22.5) // 45.0) % 8]


def bearing_to_direction_phrase(bearing_deg: float | None) -> str:
    card = bearing_to_cardinal(bearing_deg, sixteen=False)
    if not card:
        return "coincident with"
    mapping = {
        "N": "north of",
        "NE": "northeast of",
        "E": "east of",
        "SE": "southeast of",
        "S": "south of",
        "SW": "southwest of",
        "W": "west of",
        "NW": "northwest of",
    }
    return mapping[card]
