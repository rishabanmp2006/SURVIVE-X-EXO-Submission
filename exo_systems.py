"""Shared persisted mission systems for the handheld and Mission Control."""
from __future__ import annotations

from contextlib import closing, contextmanager
import json
import math
from pathlib import Path
import re
import sqlite3
import time
import uuid

from exo_geodesy import initial_bearing_deg, surface_distance_m, validate_coordinates

LANDMARK_DB = Path(__file__).resolve().parent / "data/lunar/lunar_exo.sqlite"
RESOURCES = {"oxygen": ("L", "mL"), "water": ("L", "mL"), "power": ("Wh", "mWh")}
CHANNELS = {"control", "crew", "handheld"}


def point(name, lat, lon):
    valid, error = validate_coordinates(lat, lon)
    if not valid:
        raise ValueError(error)
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ValueError("A location name of up to 80 characters is required.")
    return {"name": name.strip(), "lat": lat, "lon": lon}


def landmarks(query):
    if not LANDMARK_DB.is_file():
        return []
    key = re.sub(r"[^\w ]", "", query.casefold())[:80].strip()
    if not key:
        return []
    with closing(sqlite3.connect(LANDMARK_DB.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("""
            SELECT name, lat, lon, category, source FROM (
                SELECT clean_name AS name, lat, lon, clean_name_norm AS norm, category, 'USGS/IAU' AS source
                FROM lunar_features WHERE clean_name_norm LIKE ?
                UNION ALL
                SELECT mission_name AS name, lat, lon, name_norm AS norm, 'Landing site' AS category, 'Lunar landing catalogue' AS source
                FROM landing_sites WHERE name_norm LIKE ?
            ) ORDER BY (norm = ?) DESC, length(norm), name LIMIT 12
        """, (key + "%", key + "%", key))]


def estimate(position, target):
    if not position or not target:
        return None
    if position.get("body","Moon") != target.get("body","Moon"):
        return None
    coords = (position["lat"], position["lon"], target["lat"], target["lon"])
    from exo_geodesy import EARTH_MEAN_RADIUS_M, angular_separation_rad
    distance = EARTH_MEAN_RADIUS_M * angular_separation_rad(*coords) if position.get("body")=="Earth" else surface_distance_m(*coords)
    return {"distance_m": distance, "bearing_deg": initial_bearing_deg(*coords)}


def resource_reading(kind, quantity, capacity, rate, unit, source, warning=25, critical=10):
    if not isinstance(kind, str) or kind not in RESOURCES or unit not in RESOURCES[kind] or source not in ("Manual", "Simulated"):
        raise ValueError("Unsupported resource, unit, or source.")
    values = (quantity, capacity, rate, warning, critical)
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in values):
        raise ValueError("Resource values must be finite.")
    if not 0 <= quantity <= capacity or not 0 < capacity <= 1e9 or not (rate == 0 or 1e-9 <= rate <= 1e9):
        raise ValueError("Check quantity, capacity, and hourly consumption rate.")
    if not 0 <= critical <= warning <= 100:
        raise ValueError("Thresholds must satisfy 0 ≤ critical ≤ warning ≤ 100.")
    scale = 1 if unit == RESOURCES[kind][0] else 1000
    return dict(quantity=quantity / scale, capacity=capacity / scale, rate=rate / scale,
                unit=RESOURCES[kind][0], source=source, warning=warning, critical=critical)


class MissionSystems:
    def __init__(self, path):
        self.path = Path(path)
        with self.transaction() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
                    category TEXT NOT NULL, detail TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, mission TEXT NOT NULL,
                    kind TEXT NOT NULL, at REAL NOT NULL, value TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS reading_stream ON readings(mission, kind, id);
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY, sender TEXT NOT NULL, channel TEXT NOT NULL,
                    recipient TEXT NOT NULL, body TEXT NOT NULL, priority TEXT NOT NULL,
                    at REAL NOT NULL, acknowledged REAL, acknowledged_by TEXT
                );
                CREATE TABLE IF NOT EXISTS echo_reports(id TEXT PRIMARY KEY, owner TEXT, packet TEXT, sent REAL, intended TEXT);
                CREATE TABLE IF NOT EXISTS echo_attempts(id TEXT PRIMARY KEY, at REAL, attempts INTEGER);
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, channel TEXT NOT NULL,
                    token_hash TEXT UNIQUE NOT NULL, last_seen REAL
                );
            """)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=3, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _read(db, key, default=None):
        row = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    @staticmethod
    def _write(db, key, value):
        db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (key, json.dumps(value, allow_nan=False)))

    @staticmethod
    def _event(db, category, detail):
        db.execute("INSERT INTO events(at, category, detail) VALUES (?, ?, ?)",
                   (time.time(), category, detail[:300]))
        db.execute("DELETE FROM events WHERE id <= (SELECT MAX(id) - 2000 FROM events)")

    def event(self, category, detail):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            self._event(db, category, detail)

    def events(self, category=None, limit=2000):
        with self.transaction() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM events WHERE (? IS NULL OR category=?) ORDER BY id DESC LIMIT ?",
                (category, category, limit))]

    def get(self, key, default=None):
        with self.transaction() as db:
            return self._read(db, key, default)

    def set(self, key, value, category, detail):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            self._write(db, key, value)
            self._event(db, category, detail)

    def nav(self, mission):
        mid = mission["mission_id"]
        waypoints = [dict(name=w["name"], lat=w["lunar_lat"], lon=w["lunar_lon"],
                          id=w["waypoint_id"]) for w in mission.get("waypoints", [])]
        with self.transaction() as db:
            state = self._read(db, f"nav:{mid}", {})
        base = next((w for w in waypoints if w["id"] == mission.get("base_waypoint_id")), None)
        if mid == "LUNA-01" and base is None:
            base = next((w for w in waypoints if w["id"] == "WP-HAB-00"), None)
        state.setdefault("base", base)
        state.setdefault("position", None)
        state.setdefault("target", None)
        state["waypoints"] = waypoints + state.get("waypoints", [])
        state["guidance"] = estimate(state["position"], state["target"])
        state["return"] = estimate(state["position"], state["base"])
        return state

    def clear_target(self, mid):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            state=self._read(db,f"nav:{mid}",{})
            state["target"]=None
            self._write(db,f"nav:{mid}",state)
            self._event(db,"Navigation",f"Lunar guidance stopped · {mid}")

    def update_nav(self, mid, action, data):
        if action not in ("position", "target", "base", "waypoint"):
            raise ValueError("Unknown navigation action.")
        item = point(data.get("name"), data.get("lat"), data.get("lon"))
        if "body" in data:
            if data["body"] not in ("Earth","Moon"):
                raise ValueError("Unknown celestial body")
            item.update(body=data["body"], category=str(data.get("category","Location"))[:64],
                        source=str(data.get("source","Manual"))[:80])
        if action == "position":
            if data.get("source") not in ("Manual", "Simulated"):
                raise ValueError("Select Manual or Simulated lunar position.")
            item.update(source=data["source"], at=time.time())
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            key = f"nav:{mid}"
            state = self._read(db, key, {})
            if action == "waypoint":
                items = state.setdefault("waypoints", [])
                if len(items) >= 100:
                    raise ValueError("Saved waypoint limit reached.")
                item["id"] = uuid.uuid4().hex
                items.append(item)
            else:
                state[action] = item
            self._write(db, key, state)
            self._event(db, "Navigation", f"Lunar {action} updated · {mid} · {item['name']} {item['lat']:.4f},{item['lon']:.4f}")

    def record(self, mid, kind, reading):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT value FROM readings WHERE mission=? AND kind=? ORDER BY id DESC LIMIT 1",(mid,kind)).fetchone()
            def level(r):
                pct = 100*r["quantity"]/r["capacity"]
                return "Critical" if pct<=r["critical"] else "Warning" if pct<=r["warning"] else "Current"
            before = level(json.loads(previous[0])) if previous else "Unknown"
            if before != level(reading):
                self._event(db,"Resources",f"{mid} {kind}: {before} to {level(reading)}")
            db.execute("INSERT INTO readings(mission, kind, at, value) VALUES (?, ?, ?, ?)",
                       (mid, kind, time.time(), json.dumps(reading, allow_nan=False)))
            db.execute("""DELETE FROM readings WHERE mission=? AND kind=? AND id IN (
                SELECT id FROM readings WHERE mission=? AND kind=? ORDER BY id DESC LIMIT -1 OFFSET 1000
            )""", (mid, kind, mid, kind))
            self._event(db, "Resources", f"{mid} {kind.title()} {reading['quantity']:g} {reading['unit']} ({reading['source']})")

    def resources(self, mid, history=0, config=None):
        output = {}
        with self.transaction() as db:
            for kind, units in RESOURCES.items():
                rows = db.execute("""SELECT at, value FROM readings WHERE mission=? AND kind=?
                    ORDER BY id DESC LIMIT ?""", (mid, kind, max(1, history))).fetchall()
                readings = [dict(json.loads(r["value"]), at=r["at"]) for r in rows]
                if not readings:
                    output[kind] = {"unit": units[0], "status": "Unknown", "hours": None,
                                    "configuration": (config or {}).get(kind, {})}
                    continue
                current = dict(readings[0])
                pct = 100 * current["quantity"] / current["capacity"]
                age = time.time() - current["at"]
                status = "Stale" if not 0 <= age <= 1800 else (
                    "Critical" if pct <= current["critical"] else "Warning" if pct <= current["warning"] else "Current")
                hours = (0 if not current["quantity"] else current["quantity"] / current["rate"]
                         if current["rate"] else None)
                current.update(percent=pct, status=status, hours=hours if status != "Stale" else None)
                if history:
                    current["history"] = list(reversed(readings))
                output[kind] = current
        estimates = [(value["hours"], key) for key, value in output.items() if value["hours"] is not None]
        complete = all(value["status"] not in {"Unknown", "Stale"} for value in output.values())
        hours, limiting = min(estimates) if estimates else (None, None)
        return dict(readings=output, hours=hours if complete else None,
                    limiting=limiting if complete else None)

    @staticmethod
    def _send(db, message_id, sender, channel, recipient, body, priority):
        if not isinstance(recipient, str) or channel not in CHANNELS or recipient not in CHANNELS or priority not in ("Normal", "Emergency"):
            raise ValueError("Unknown channel or priority.")
        if not isinstance(body, str) or not body.strip() or len(body) > 1000:
            raise ValueError("Enter a message of up to 1000 characters.")
        if not isinstance(message_id, str) or not re.fullmatch(r"[0-9a-f-]{32,36}", message_id):
            raise ValueError("Use a stable message identifier.")
        existing = db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
        fields = (sender, channel, recipient, body.strip(), priority)
        if existing:
            if tuple(existing[k] for k in ("sender", "channel", "recipient", "body", "priority")) != fields:
                raise ValueError("Message identifier already in use.")
            return
        db.execute("""INSERT INTO messages(id,sender,channel,recipient,body,priority,at)
                      VALUES(?,?,?,?,?,?,?)""", (message_id, *fields, time.time()))
        MissionSystems._event(db, "Echo Link", f"{priority} message queued for {recipient}")

    def send(self, message_id, sender, channel, recipient, body, priority="Normal"):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            self._send(db, message_id, sender, channel, recipient, body, priority)

    def messages(self, device, channel, limit=100, offset=0):
        with self.transaction() as db:
            rows = db.execute("""
                WITH ranked AS (
                  SELECT m.*,d.name AS sender_name,r.packet,a.at AS attempted_at,a.attempts,
                    (m.recipient=? AND m.acknowledged IS NULL) AS pending,
                    ROW_NUMBER() OVER (PARTITION BY m.priority,(m.recipient=? AND m.acknowledged IS NULL)
                      ORDER BY COALESCE(a.at,0),m.at,m.id) AS n
                  FROM messages m LEFT JOIN devices d ON d.id=m.sender LEFT JOIN echo_reports r ON r.id=m.id LEFT JOIN echo_attempts a ON a.id=m.id
                  WHERE (m.sender=? OR m.recipient=?) AND (r.intended IS NULL OR r.intended=? OR m.sender=?)
                ) SELECT * FROM ranked ORDER BY pending DESC,
                    CASE WHEN pending THEN CASE WHEN priority='Emergency' THEN n + (n-1)/3 ELSE n*4 END END,
                    at DESC,id DESC LIMIT ? OFFSET ?
            """, (channel,channel,device,channel,device,device,limit,offset)).fetchall()
            return [dict(row,packet=json.loads(row["packet"]) if row["packet"] else None) for row in rows]

    def conversation(self, peer, offset=0, limit=4):
        with self.transaction() as db:
            rows = db.execute("""SELECT m.*,r.packet,a.at AS attempted_at,COALESCE(a.attempts,0) AS attempts
                FROM messages m LEFT JOIN echo_reports r ON m.id=r.id LEFT JOIN echo_attempts a ON a.id=m.id
                WHERE (m.sender='handheld' AND m.recipient=?) OR (m.recipient='handheld' AND m.channel=?)
                ORDER BY m.at DESC,m.id DESC LIMIT ? OFFSET ?""",(peer,peer,limit,offset))
            return [dict(r,packet=json.loads(r["packet"]) if r["packet"] else None) for r in rows]

    def offered(self, ids, device, channel):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            for mid in ids:
                db.execute("""INSERT INTO echo_attempts SELECT id,?,1 FROM messages
                    WHERE id=? AND sender!=? AND recipient=? AND acknowledged IS NULL
                    AND NOT EXISTS(SELECT 1 FROM echo_reports WHERE echo_reports.id=messages.id AND intended IS NOT NULL AND intended!=?)
                    ON CONFLICT(id) DO UPDATE SET at=excluded.at,attempts=attempts+1""",
                           (time.time(),mid,device,channel,device))

    def incident_report(self, incident_id):
        with self.transaction() as db:
            row = db.execute("SELECT acknowledged FROM messages WHERE id=?", (incident_id,)).fetchone()
            return dict(row) if row else None

    def acknowledge(self, message_id, device, channel):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT recipient, sender, acknowledged FROM messages WHERE id=?", (message_id,)).fetchone()
            target = db.execute("SELECT intended FROM echo_reports WHERE id=?", (message_id,)).fetchone()
            if (target and target[0] and target[0] != device) or not row or row["recipient"] != channel or row["sender"] == device:
                raise ValueError("Message is unavailable to this receiver.")
            if row["acknowledged"] is None:
                db.execute("UPDATE messages SET acknowledged=?, acknowledged_by=? WHERE id=?",
                           (time.time(), device, message_id))
                self._event(db, "Echo Link", f"Receiver acknowledgement from {channel} · {message_id[:8]}")

    def set_incident(self, mission, procedure_id=None, *, close=False):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._read(db, "incident")
            if close:
                if not current or current.get("closed_at"):
                    raise ValueError("No incident is active.")
                current["closed_at"] = time.time()
                self._event(db, "Contingency", "Incident closed")
            else:
                if current and not current.get("closed_at"):
                    raise ValueError("Close the active incident first.")
                procedure = next((p for p in mission.get("contingency_procedures", [])
                                  if p["contingency_id"] == procedure_id), None)
                if procedure_id and not procedure:
                    raise ValueError("No approved procedure is available for that selection.")
                current = dict(id=uuid.uuid4().hex, mission=mission["mission_id"], procedure=procedure,
                               opened_at=time.time(), closed_at=None)
                self._event(db, "Contingency", "Incident opened" if procedure else "Incident opened without a procedure")
                self._send(db, current["id"], "handheld", "handheld", "control",
                           f"Fictional incident opened for {mission['mission_id']}. "
                           + (procedure["contingency_id"] if procedure else "No approved procedure linked."),
                           "Emergency")
            self._write(db, "incident", current)
