"""Offline player-centered radar shared by the handheld and Mission Control."""
from contextlib import closing
from functools import lru_cache
from itertools import zip_longest
import math
import time

from exo_geodesy import (EARTH_MEAN_RADIUS_M, LUNAR_MEAN_RADIUS_M, angular_separation_rad,
                         initial_bearing_deg, normalize_lon_signed)
from exo_systems import LANDMARK_DB, landmarks, point
from places import PlacesDatabase, CATEGORY_LABELS
import sqlite3

RANGES = (100, 250, 500, 1000, 2000, 5000)
LOCAL_LIMIT_M = 25000
ENV_EARTH = "EARTH"
ENV_SPACE = "SPACE"
DEMO = dict(name="Bengaluru demo", lat=12.9614692, lon=77.5736889,
            source="Simulated", body="Earth", category="Position")

EARTH_NEARBY_CATEGORIES = (
    (None, "All Nearby"),
    ("hospital", "Hospitals"),
    ("clinic", "Clinics / Med"),
    ("police", "Police"),
    ("water_source", "Water Sources"),
    ("shelter", "Shelters"),
    ("settlement", "Settlements"),
)


def category_label(category):
    if category is None:
        return "All Nearby"
    return CATEGORY_LABELS.get(category, str(category).replace("_", " ").title())


def tagged(item):
    return dict({"body": "Moon", "source": "Mission", "category": "Waypoint"}, **item) if item else None


def vector(origin, item):
    if not origin or not item or origin["body"] != item["body"]:
        return None
    coords = (origin["lat"], origin["lon"], item["lat"], item["lon"])
    radius = EARTH_MEAN_RADIUS_M if origin["body"] == "Earth" else LUNAR_MEAN_RADIUS_M
    return dict(distance_m=radius * angular_separation_rad(*coords), bearing_deg=initial_bearing_deg(*coords))


def describe(pos, item, limit, body="Earth"):
    if item["body"] != (pos["body"] if pos else body):
        return dict(kind="cross-body", message="Earth–Moon mean separation ≈ 384,400 km")
    relative = vector(pos, item)
    if relative is None:
        return dict(kind="no_origin", message="Origin unavailable - save target for GPS lock")
    local = relative["distance_m"] <= limit
    return dict(**relative, kind="local" if local else "distant",
                message="Local destination" if local else "Outside local guidance range")


def terrestrial(p):
    return dict(name=p.name, lat=p.lat, lon=p.lon, category=p.category, body="Earth", source=p.source)


EMERGENCY = frozenset(("hospital", "clinic", "police", "water_source", "shelter"))
DOT_LIMIT = 12
SCOPE_RADIUS = 72


def marker_offset(item, radius):
    angle = math.radians(item.get("bearing_deg") or 0)
    pixels = min(1, item["distance_m"] / radius) * SCOPE_RADIUS
    return round(math.sin(angle)*pixels), round(-math.cos(angle)*pixels)


def earth_place(place):
    tags = (place.metadata or {}).get("tags", {})
    address = ", ".join(str(tags[k]) for k in ("addr:street", "addr:city") if tags.get(k))
    return dict(terrestrial(place), place_id=place.id, region=address or place.region_id or "")


@lru_cache(maxsize=8)
def earth_cell(path, world, lat, lon, radius, category):
    # Rounding to .001 degrees moves a cell centre at most 79 metres.
    km = (radius + 100) / 1000
    rows, status = [], ""
    if category != "features":
        try:
            with closing(PlacesDatabase(path, read_only=True)) as db:
                rows = [earth_place(p) for p in db.search_nearby(lat, lon, km, category=category, limit=1000)
                        if not p.is_test_data]
        except (sqlite3.Error, OSError, ValueError):
            status = "OSM unavailable"
    if world and category in (None, "settlement", "features"):
        from global_places import Gazetteer
        try:
            with closing(Gazetteer(world)) as gaz:
                if not gaz.grid.is_file():
                    return rows, "No world index"
                for p in gaz.nearby(lat, lon, km, 256, settlements=category=="settlement"):
                    if category != "features" or p.metadata["class"] != "P":
                        rows.append(earth_place(p))
        except (sqlite3.Error, OSError, ValueError):
            # A broken optional index must not take down regional guidance.
            return rows, "World index unavailable"
    return rows, status


def earth_dots(origin, rows, radius):
    """Rank in actual screen space. Never shift a POI to make it fit."""
    from global_places import normalize
    ranked = []
    for item in rows:
        rel = vector(origin, item)
        if rel["distance_m"] > radius or rel["bearing_deg"] is None:
            continue
        x, y = marker_offset(rel, radius)
        if x*x+y*y < 100:  # leave the validated heading arrow unobscured
            continue
        priority = 0 if item["category"] in EMERGENCY else 1
        ranked.append((priority, rel["distance_m"], x, y, dict(item, **rel)))
    ranked.sort(key=lambda row: row[:2])
    dots, occupied, names = [], [], {}
    # Rotate through range bands so dense streets do not monopolize the scope.
    bands = [[], [], []]
    for row in ranked:
        bands[min(2, int(3*row[1]/radius))].append(row)
    for group in zip_longest(*bands):
        for row in group:
            if row is None:
                continue
            _, _, x, y, item = row
            if any((x-a)**2+(y-b)**2 < 14**2 for a,b in occupied):
                continue
            name = normalize(item["name"])
            if any(vector(other,item)["distance_m"] < 100 for other in names.get(name, ())):
                continue
            names.setdefault(name, []).append(item)
            occupied.append((x,y))
            dots.append(item)
            if len(dots) == DOT_LIMIT:
                return dots
    return dots


@lru_cache(maxsize=48)
def lunar_cell(lat, lon, radius):
    span = math.degrees((radius + 200) / LUNAR_MEAN_RADIUS_M)
    with closing(sqlite3.connect(LANDMARK_DB.as_uri()+"?mode=ro", uri=True)) as db:
        return [dict(name=n, lat=a, lon=b, category=c, body="Moon", source="USGS/IAU")
                for n,a,b,c in db.execute("SELECT clean_name,lat,lon,category FROM lunar_features WHERE lat BETWEEN ? AND ?", (lat-span,lat+span))]


@lru_cache(maxsize=48)
def visible(path, body, lat, lon, radius):
    origin = dict(body=body, lat=lat, lon=lon)
    if body == "Earth":
        return earth_dots(origin, earth_cell(path,None,round(lat,3),round(lon,3),radius,None)[0],radius)
    nearby = []
    for item in lunar_cell(round(lat,3),round(lon,3),radius):
        rel = vector(origin,item)
        if rel["distance_m"] <= radius:
            nearby.append(dict(item, **rel))
    nearby.sort(key=lambda p:(p["distance_m"], p["category"] not in ("hospital","clinic")))
    return nearby[:12]


class Radar:
    def __init__(self, ui):
        self.ui = ui
        self.last = self.start = None
        self.transition = 0
        self.last_stamp = None
        self.dot_filter = None
        self._dot_job = self._dot_key = None
        self._dot_rows = []
        self.dot_status = ""
        self._projection = None

    def _earth_scope(self, pos, radius):
        world = getattr(self.ui, "global_path", None)
        key = (self.ui.places_db.db_path, world if world and world.is_file() else None,
               round(pos["lat"],3), round(pos["lon"],3), radius, self.dot_filter)
        executor = getattr(self.ui,"search_executor",None)
        # Production shares the single SQLite search worker. Never queue a trail of fixes.
        if self._dot_job and self._dot_job[1].done():
            completed, job = self._dot_job
            self._dot_job = None
            self._dot_rows, self.dot_status = job.result()
            self._dot_key = completed
        if key != self._dot_key:
            if executor is None:
                self._dot_rows, self.dot_status = earth_cell(*key)
                self._dot_key = key
            else:
                if self._dot_job is None:
                    self._dot_job = (key, executor.submit(earth_cell,*key))
                self.dot_status = "Finding places"
                if not self._dot_key or key[-1] != self._dot_key[-1] or key[:2] != self._dot_key[:2]:
                    return []
        projection = (self._dot_key, pos["lat"], pos["lon"], radius)
        if self._projection != projection:
            self._dots = earth_dots(pos,self._dot_rows,radius)
            self._projection = projection
        return self._dots


    @property
    def key(self):
        return "radar:" + self.ui.mission_mgr.package["mission_id"]

    def config(self):
        return self.ui.systems.get(self.key, {})

    def configure(self, key, value):
        store = self.ui.systems
        with store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            config = store._read(db, self.key, {})
            config[key] = value
            store._write(db, self.key, config)

    def interpolated(self, now):
        pos = dict(self.last)
        if self.start:
            t = min(1., max(0., (now-self.transition)/0.65))
            pos["lat"] = self.start["lat"] + t*(pos["lat"]-self.start["lat"])
            pos["lon"] = normalize_lon_signed(self.start["lon"] + t*normalize_lon_signed(pos["lon"]-self.start["lon"]))
        return pos

    def env_mode(self, config=None):
        cfg = self.config() if config is None else config
        mode = cfg.get("env_mode")
        if mode in (ENV_EARTH, ENV_SPACE):
            return mode
        pos = cfg.get("position")
        if isinstance(pos, dict) and pos.get("body") == "Moon":
            return ENV_SPACE
        return ENV_EARTH

    def earth_categories(self):
        """Return verified Earth OSM categories present in the configured offline DB."""
        counts = {}
        try:
            db_path = getattr(getattr(self.ui, "places_db", None), "db_path", None)
            if db_path:
                with closing(PlacesDatabase(db_path, read_only=True)) as db:
                    rows = db.conn.execute("SELECT category, COUNT(*) FROM places GROUP BY category").fetchall()
                    counts = {str(r[0]): int(r[1]) for r in rows}
        except Exception:
            counts = {}
        out = [(None, "All Nearby", sum(counts.values()))]
        for cat, label in EARTH_NEARBY_CATEGORIES:
            if cat is None:
                continue
            if counts.get(cat, 0) > 0:
                out.append((cat, label, counts[cat]))
        world = getattr(self.ui,"global_path",None)
        if world and world.is_file() and world.with_suffix(".grid").is_file():
            if not counts.get("settlement"):
                out.append(("settlement","Settlements",0))
            out.append(("features","Geo features",0))
        return out

    def nearby_earth(self, category=None, radius_km=None, limit=25):
        """Return nearby Earth POIs around the valid Earth origin, strictly sorted by distance."""
        config = self.config()
        sensors = self.ui.navigation_state()
        pos, status, guidance_ok = self.origin(config, sensors, env_override=ENV_EARTH)
        if not (pos and guidance_ok and pos.get("body") == "Earth"):
            return [], status, False
        db_path = getattr(getattr(self.ui, "places_db", None), "db_path", None)
        if not db_path:
            return [], "Offline places DB unavailable", False
        limit_m = config.get("limit", LOCAL_LIMIT_M)
        rad_km = float(radius_km) if radius_km is not None else max(1.0, limit_m / 1000.0)
        with closing(PlacesDatabase(db_path, read_only=True)) as db:
            coverage = db.coverage_state(pos["lat"], pos["lon"])
            places = db.search_nearby(pos["lat"], pos["lon"], radius_km=rad_km, category=category, limit=limit)
        world = getattr(self.ui, "global_path", None)
        if world and world.is_file() and category in (None, "settlement", "features"):
            from global_places import Gazetteer, merge_results
            with closing(Gazetteer(world)) as gaz:
                nearby = gaz.nearby(pos["lat"], pos["lon"], rad_km,
                                    256 if category=="features" else limit, category=="settlement")
                if category=="features":
                    nearby = [p for p in nearby if p.metadata["class"] != "P"][:limit]
                places = merge_results([], [p for p in places if not p.is_test_data], nearby, limit*2)
        items = []
        for p in places:
            if p.is_test_data:
                continue
            item = terrestrial(p)
            items.append(dict(item, **describe(pos, item, limit_m, body="Earth")))
        items.sort(key=lambda item: item.get("distance_m", math.inf))
        return items[:limit], coverage, True

    def nearby_space(self):
        """Return lunar mission waypoints and nearby USGS/IAU lunar landmarks."""
        nav = self.ui.systems.nav(self.ui.mission_mgr.package)
        mission_wps = [
            dict(name=w["name"], lat=w["lat"], lon=w["lon"], body="Moon", source="Mission", category="Waypoint")
            for w in nav.get("waypoints", [])
        ]
        seen = {(w["name"], round(w["lat"], 3), round(w["lon"], 3)) for w in mission_wps}
        try:
            with closing(sqlite3.connect(LANDMARK_DB.as_uri() + "?mode=ro", uri=True)) as db:
                rows = db.execute(
                    "SELECT clean_name, lat, lon, category FROM lunar_features ORDER BY clean_name LIMIT 40"
                ).fetchall()
                for n, a, b, c in rows:
                    entry = dict(name=n, lat=a, lon=b, category=c, body="Moon", source="USGS/IAU")
                    key = (entry["name"], round(entry["lat"], 3), round(entry["lon"], 3))
                    if key not in seen:
                        seen.add(key)
                        mission_wps.append(entry)
        except Exception:
            for lm in landmarks("a"):
                entry = dict(lm, body="Moon", source=lm.get("source", "USGS/IAU"), category=lm.get("category", "Landmark"))
                key = (entry["name"], round(entry["lat"], 3), round(entry["lon"], 3))
                if key not in seen:
                    seen.add(key)
                    mission_wps.append(entry)
        return mission_wps

    def origin(self, config, sensors, env_override=None):
        env = env_override if env_override in (ENV_EARTH, ENV_SPACE) else self.env_mode(config)
        supplied = config.get("position")
        if env == ENV_SPACE:
            if supplied and supplied.get("body") == "Moon":
                return supplied, supplied["source"], True
            return None, "Lunar position unset", False

        if supplied and supplied.get("body", "Earth") == "Earth":
            return supplied, supplied["source"], True
        report = self.ui.position_report() if hasattr(self.ui, "position_report") else None
        now = time.monotonic()
        if report is not None:
            if report.guidance_allowed and report.current_position is not None:
                cur = report.current_position
                source = cur["source"]
                status_label = report.source_detail or source
                sample = dict(cur)
                if self.last and self.last["source"] == source and cur["timestamp"] < self.last_stamp:
                    return self.interpolated(now), status_label, True
                if not self.last or cur["timestamp"] != self.last_stamp:
                    if self.last and self.last["source"] == source and 0 < cur["timestamp"] - self.last_stamp < 10:
                        if vector(self.last, sample)["distance_m"] < max(3, (cur.get("accuracy_m") or 0) * 0.5):
                            sample.update(lat=self.last["lat"], lon=self.last["lon"])
                        self.start = self.interpolated(now)
                    else:
                        self.start = None
                    self.last, self.transition, self.last_stamp = sample, now, cur["timestamp"]
                return self.interpolated(now), status_label, True
            # Position integrity insufficient (STALE / REJECTED / RECOVERING / UNAVAILABLE):
            # Never convert last_reliable into an active steering position.
            hist = dict(report.last_reliable) if report.last_reliable else None
            age_s = max(0, int(report.age_sec)) if report.age_sec is not None else None
            lbl = report.state.value.title() + (f" ({age_s}s)" if age_s is not None else "")
            return hist, lbl, False

        gps = sensors.gps
        if sensors.has_position:
            source = gps.sensor_mode.value
            sample = dict(name="Current position", lat=gps.lat, lon=gps.lon, source=source,
                          body="Earth", category="Position", at=gps.timestamp, provenance=gps.provenance)
            if self.last and self.last["source"] == source and gps.timestamp < self.last_stamp:
                return self.interpolated(now), source, True
            if not self.last or gps.timestamp != self.last_stamp:
                if self.last and self.last["source"] == source and 0 < gps.timestamp-self.last_stamp < 10:
                    if vector(self.last,sample)["distance_m"] < max(3, (gps.accuracy_m or 0)*0.5):
                        sample.update(lat=self.last["lat"], lon=self.last["lon"])
                    self.start = self.interpolated(now)
                else:
                    self.start = None
                self.last, self.transition, self.last_stamp = sample, now, gps.timestamp
            return self.interpolated(now), source, True
        return (dict(self.last) if self.last else None), ("Last fix · GPS unavailable" if self.last else "GPS unavailable"), False

    def search(self, query, position, *, category=None, include_moon=True):
        if not query.strip():
            return []
        env = self.env_mode()
        active_body = (position or {}).get("body") or ("Moon" if env == ENV_SPACE else "Earth")
        results = []
        if env == ENV_EARTH:
            places = []
            earth = position if position and position.get("body") == "Earth" else {}
            db_path = getattr(getattr(self.ui, "places_db", None), "db_path", None)
            if db_path:
                with closing(PlacesDatabase(db_path, read_only=True)) as db:
                    places = db.search_by_name(query, category=category, limit=24, ref_lat=earth.get("lat"), ref_lon=earth.get("lon"))
                results.extend(terrestrial(p) for p in places if not p.is_test_data)
            world = getattr(self.ui, "global_path", None)
            if world and world.is_file() and category in (None, "settlement"):
                from global_places import Gazetteer
                with closing(Gazetteer(world)) as gazetteer:
                    from global_places import merge_results
                    matches = gazetteer.search(query, settlements=bool(category))
                    results = [terrestrial(p) for p in merge_results([], [p for p in places if not p.is_test_data], matches, 48)]
        if include_moon and (env == ENV_SPACE or (not results and category is None)):
            # When browsing in SPACE mode, search lunar mission waypoints too.
            if active_body == "Moon" or env == ENV_SPACE:
                try:
                    nav = self.ui.systems.nav(self.ui.mission_mgr.package)
                    q_cf = query.strip().casefold()
                    for w in nav.get("waypoints", []):
                        if q_cf in w["name"].casefold():
                            results.append(dict(name=w["name"], lat=w["lat"], lon=w["lon"],
                                                body="Moon", source="Mission", category="Waypoint"))
                except Exception:
                    pass
            results += [dict(item, body="Moon", source=item.get("source", "USGS/IAU"),
                             category=item.get("category", "Landmark")) for item in landmarks(query)]
        return sorted(results, key=lambda item: (item["body"] != active_body,
                      item["name"].casefold() != query.casefold(), (vector(position, item) or {}).get("distance_m", math.inf)))

    def snapshot(self, query=""):
        config = self.config()
        env = self.env_mode()
        sensors = self.ui.navigation_state()
        report = getattr(sensors, "integrity", None)
        pos, status, guidance_ok = self.origin(config, sensors, env_override=env)
        nav = self.ui.systems.nav(self.ui.mission_mgr.package)
        radius = config.get("range", 1000)
        limit = config.get("limit", LOCAL_LIMIT_M)
        active_body = (pos or {}).get("body") or ("Moon" if env == ENV_SPACE else "Earth")
        nearby = []
        if pos and guidance_ok:
            if active_body == "Earth":
                nearby = self._earth_scope(pos, radius)
            else:
                nearby = visible(self.ui.places_db.db_path, active_body, pos["lat"], pos["lon"], radius)
        heading, reference = None, "Heading unavailable"
        compass_state, compass_reason = "UNAVAILABLE", ""
        if active_body == "Earth":
            raw_compass = sensors.compass
            if raw_compass is None and hasattr(self.ui, "live_sensors") and getattr(self.ui, "live_sensors", None):
                try:
                    raw_compass = self.ui.live_sensors.compass()
                except Exception:
                    raw_compass = None
            if raw_compass is not None:
                c_ok, _ = raw_compass.validate()
                if c_ok:
                    compass_state = "LIVE"
                    heading = sensors.true_heading
                    reference = "True north"
                    if heading is None:
                        heading, reference = raw_compass.magnetic_heading_deg, "Magnetic"
                    if sensors.gps.sensor_mode.name == "SIMULATED":
                        reference = "Simulated " + reference.lower()
                elif not raw_compass.is_calibrated:
                    compass_state = "UNCALIBRATED"
                elif raw_compass.magnetic_disturbance:
                    compass_state = "DISTURBED"
                    compass_reason = str(raw_compass.disturbance_reason or "FIELD")
                else:
                    compass_state = "STALE"
            if heading is not None:
                heading = float(heading) % 360.0
        state = dict(
            env_mode=env,
            position=pos,
            status=status,
            source_detail=(config["position"]["source"] if (config.get("position") and config["position"].get("body") == active_body) else (report.source_detail if (report is not None and active_body == "Earth") else status)),
            heading=heading,
            reference=reference,
            compass_state=compass_state,
            compass_reason=compass_reason,
            range=radius,
            limit=limit,
            nearby=nearby[:12],
            target=tagged(nav["target"]),
            base=tagged(nav["base"]),
            guidance_allowed=guidance_ok,
            integrity=report.to_dict() if (report is not None and active_body == "Earth") else None,
        )
        for key in ("target", "base"):
            if state[key]:
                if guidance_ok and pos:
                    state[key] = dict(state[key], **describe(pos, state[key], limit, body=active_body))
                elif pos is None and state[key]["body"] == active_body:
                    state[key] = dict(
                        state[key],
                        kind="awaiting_origin",
                        distance_m=None,
                        bearing_deg=None,
                        message="Destination saved - waiting for GPS origin",
                    )
                else:
                    msg = report.reason if (report is not None and active_body == "Earth") else "Position unavailable"
                    state[key] = dict(state[key], kind="suppressed", distance_m=None, bearing_deg=None, message=msg)
        state["guidance"] = vector(pos, state["target"]) if (guidance_ok and pos) else None
        state["return"] = vector(pos, state["base"]) if (guidance_ok and pos) else None
        if report is not None and active_body == "Earth" and not guidance_ok:
            state["validity"] = report.state.value.lower()
        elif report is not None and active_body == "Earth":
            state["validity"] = "degraded" if report.state.value == "DEGRADED" else "available"
        else:
            state["validity"] = "available" if (pos and guidance_ok) else "unavailable"
        state["results"] = [
            dict(p, **(describe(pos, p, limit, body=active_body) if (guidance_ok and pos)
                       else describe(None, p, limit, body=active_body)))
            for p in self.search(query, pos)
        ] if query else []
        return state

    def change(self, action, data):
        mid = self.ui.mission_mgr.package["mission_id"]
        if action == "env":
            val = (data or {}).get("value")
            if val not in (ENV_EARTH, ENV_SPACE):
                val = ENV_SPACE if self.env_mode() == ENV_EARTH else ENV_EARTH
            self.configure("env_mode", val)
            pos = self.config().get("position")
            if isinstance(pos, dict) and pos.get("body") != ("Moon" if val == ENV_SPACE else "Earth"):
                self.configure("position", None)
        elif action == "range" and data.get("value") in RANGES:
            self.configure("range",data["value"])
        elif action == "limit" and data.get("value") in (5000,25000,50000):
            self.configure("limit",data["value"])
        elif action == "clear":
            self.ui.systems.clear_target(mid)
        elif action in ("sensor","demo"):
            if action == "demo":
                self.configure("env_mode", ENV_EARTH)
            self.configure("position", dict(DEMO,at=time.time()) if action == "demo" else None)
        elif action == "position":
            item = point(data.get("name","Supplied position"),data.get("lat"),data.get("lon"))
            body, source = data.get("body","Earth"), data.get("source","Manual")
            if body not in ("Earth","Moon") or source not in ("Manual","Simulated"):
                raise ValueError("Invalid supplied position")
            self.configure("env_mode", ENV_SPACE if body == "Moon" else ENV_EARTH)
            self.configure("position",dict(item,body=body,source=source,category="Position",at=time.time()))
        elif action in ("target","base","here","return"):
            state = self.snapshot()
            if action == "here":
                if not state["position"] or not state["guidance_allowed"]:
                    raise ValueError("Origin position unavailable")
                item = state["position"]
            elif action == "return":
                if not state["base"]:
                    raise ValueError("No saved base location")
                item = state["base"]
            else:
                item = data
            if not item or item.get("body") not in ("Earth","Moon"):
                raise ValueError("A known location is required")
            point(item.get("name"),item.get("lat"),item.get("lon"))
            active_body = (state["position"] or {}).get("body") or ("Moon" if self.env_mode() == ENV_SPACE else "Earth")
            if item["body"] != active_body:
                raise ValueError("Earth–Moon mean separation ≈ 384,400 km")
            op_kind = "target" if action in ("target","return") else "base"
            self.ui.systems.update_nav(mid, op_kind, item)
            if op_kind == "target" and item["body"] == "Earth" and hasattr(self.ui, "waypoint_mgr") and self.ui.waypoint_mgr:
                # Let Screen.NAVIGATION / Turn Arrow follow the newly chosen Earth radar target without mutating waypoints.json
                self.ui.waypoint_mgr.active_waypoint_name = None
        else:
            raise ValueError("Unknown radar setting")
