"""Deterministic Echo Link packets and local terminal availability."""
import json
import os
import time
import uuid
from collections import Counter
from datetime import datetime, timezone

CATEGORIES = ("Communication failure", "Navigation uncertainty", "Equipment malfunction",
              "Low resources", "Assistance requested", "Other incident")


def utc(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def optical_pages(packet):
    """Each page is ordinary text. Split at field boundaries for the 320x240 display."""
    header = f"{packet['type'].upper()} {packet['id']}\n{utc(packet['created'])}"
    parts = [f"Mission {packet['mission']} {packet['name'][:64]}",
             f"Incident {packet.get('category') or (packet.get('incident') or {}).get('id') or 'none recorded'}"]
    pos = packet['position']
    parts.append(f"Position {pos['lat']:.4f},{pos['lon']:.4f} {pos['source']} {pos['validity']}" if pos else "Position unknown")
    for name, r in packet['resources']['readings'].items():
        value = f"{r['quantity']:g}{r['unit']} {r['source']}" if 'quantity' in r else "unavailable"
        parts.append(f"{name.title()} {value} {r['status']}")
    hours = packet['resources']['hours']
    parts.append(f"Endurance {hours:.2f}h {packet['resources']['limiting']}" if hours is not None else "Endurance unknown")
    parts.append("Compact: notes, task list and event detail omitted")
    def brief(r):
        if "quantity" not in r:
            return "?"
        return f"{r['quantity']:.3g}{r['unit']} {r['source'][:3]} {r['status'][:4]}"
    stamp = datetime.fromtimestamp(packet["created"],timezone.utc).strftime("%Y%m%d %H%MZ")
    core = [("STATUS" if packet["type"]=="Mission status" else packet["type"])+" "+packet['id'][:8],stamp+" "+packet["mission"][:16]]
    core.extend({"oxygen":"O2","water":"H2O","power":"PWR"}[k]+" "+brief(packet["resources"]["readings"][k]) for k in ("oxygen","water","power"))
    core.append(packet.get("category") or ("INCIDENT ACTIVE" if packet["incident"] else "NO INCIDENT"))
    core.append("POS "+(f"{pos['lat']:.2f} {pos['lon']:.2f} {pos['source'][:3]} {pos['validity'].split()[0]}" if pos else "UNKNOWN"))
    # QR alphanumeric mode permits a larger summary at the same physical module size.
    summary = " / ".join(core).upper()
    from exo_connectivity import qr_rectangles
    if len(qr_rectangles(summary)[1])>280:
        summary = " / ".join(core[:-1]+["POSITION ON DETAIL PAGE"]).upper()
    if len(qr_rectangles(summary)[1])>280:
        summary = " / ".join(core[:5]+["INCIDENT AND POS ON DETAIL PAGES"]).upper()
    if len(qr_rectangles(summary)[1])>280:
        summary = " / ".join(core[:4]+["MORE ON DETAIL PAGES"]).upper()
    pages = [summary, header] + [
        f"{packet['type']} {packet['id'][:8]} {i}/{len(parts)}\n{field}" for i,field in enumerate(parts,1)]
    result = []
    for page in pages:
        if len(qr_rectangles(page)[1])<=280:
            result.append(page)
        else:
            chunk = ""
            for char in page:
                if len((chunk+char).encode("utf-8"))>42:
                    result.append(f"{packet['id'][:8]} {chunk}")
                    chunk = ""
                chunk += char
            if chunk:
                result.append(f"{packet['id'][:8]} {chunk}")
    return result



class EchoLink:
    def __init__(self, ui, address):
        self.ui, self.store, self.address = ui, ui.systems, address
        self.process_id = uuid.uuid4().hex
        self.interval = max(2, int(os.getenv("EXO_ECHO_HEARTBEAT", "5")))
        self.timeout = max(self.interval * 3, int(os.getenv("EXO_ECHO_TIMEOUT", "25")))
        with self.store.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS echo_reports(id TEXT PRIMARY KEY, owner TEXT, packet TEXT, sent REAL, intended TEXT);
                CREATE TABLE IF NOT EXISTS echo_outages(id TEXT PRIMARY KEY, started REAL, first_event INTEGER,
                    restored REAL, receiver TEXT, report TEXT UNIQUE);
                CREATE TABLE IF NOT EXISTS echo_attempts(id TEXT PRIMARY KEY, at REAL, attempts INTEGER);
            """)

    def elapsed(self, contact, now):
        if contact.get("process") == self.process_id and "monotonic" in contact:
            return time.monotonic()-contact["monotonic"]
        return now-contact.get("at",0)

    def status(self):
        with self.store.transaction() as db:
            contact = self.store._read(db, "echo_contact", {})
            outage = db.execute("SELECT * FROM echo_outages ORDER BY rowid DESC LIMIT 1").fetchone()
            pending, ack = db.execute("""SELECT COUNT(CASE WHEN acknowledged IS NULL THEN 1 END),MAX(acknowledged)
                FROM messages WHERE recipient='control' AND id IN (SELECT id FROM echo_reports)""").fetchone()
        age = self.elapsed(contact,time.time())
        online = bool(contact and 0 <= age < self.timeout and not (outage and outage['restored'] is None))
        label = ("Local network unavailable" if not self.address() else "Mission Control endpoint unavailable"
                 if not online else "Mission Control connected · acknowledgement pending" if pending else "Mission Control connected")
        return dict(state=label, last_contact=contact.get("at"), receiver=contact.get("device"), last_ack=ack,
                    pending=pending, outage=dict(outage) if outage else None, heartbeat=self.interval, timeout=self.timeout)

    def snapshot(self, kind, category=None, notes="", crew=""):
        if kind not in ("Mission status", "Emergency", "Recovery") or kind == "Emergency" and category not in CATEGORIES:
            raise ValueError("Select a report type and incident category.")
        if not all(isinstance(s, str) and len(s) <= 500 for s in (notes, crew)):
            raise ValueError("Notes and manual crew status allow up to 500 characters.")
        if kind != "Emergency":
            category = None
        mgr = self.ui.mission_mgr
        mission = mgr.snapshot()
        nav = self.store.nav(mgr.package)
        radar = getattr(self.ui, "radar", None)
        active_radar = radar and (radar.config() or any(
            item and item.get("body") for item in (nav["target"],nav["base"])))
        if active_radar:
            nav = radar.snapshot()
        now = time.time()
        pos = dict(nav["position"]) if nav["position"] else None
        if pos and "at" not in pos:
            pos.update(age_seconds=None, validity=nav.get("status","Supplied"))
        elif pos:
            age = now - pos["at"]
            pos.update(age_seconds=age, validity="Current" if 0 <= age <= 1800 else "Stale or clock uncertain")
        res = self.store.resources(mission["mission_id"])
        for r in res["readings"].values():
            r["age_seconds"] = now-r["at"] if "at" in r else None
        incident = self.store.get("incident")
        return dict(id=uuid.uuid4().hex, type=kind, created=now, mission=mission["mission_id"], name=mission["title"],
                    revision=mission["revision"], crew_manual=crew or None, notes=notes, category=category,
                    phase=(mission["current_task"] or {}).get("phase_id"), tasks=[
                        dict(id=t["task_id"], title=t.get("title"), state=t["state"]) for t in mission["tasks"]],
                    position=pos, target=nav["target"], guidance=nav["guidance"], resources=res,
                    warnings=[k for k,r in res["readings"].items() if r["status"] in ("Critical","Warning","Stale")],
                    incident=incident if incident and not incident.get("closed_at") else None,
                    communication=self.status()["state"])

    def preview(self, owner, kind, **fields):
        packet = self.snapshot(kind, **fields)
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO echo_reports VALUES(?,?,?,NULL,NULL)", (packet['id'],owner,json.dumps(packet)))
            self.store._event(db, "Echo Link", f"{kind} report generated {packet['id'][:8]}")
        return packet

    def queue(self, owner, channel, rid, recipient):
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT packet,sent FROM echo_reports WHERE id=? AND owner=?", (rid,owner)).fetchone()
            if not row or channel == recipient:
                raise ValueError("Choose an available report and another destination.")
            p = json.loads(row[0])
            self.store._send(db,rid,owner,channel,recipient,f"{p['type']} report · {p['mission']} · {p['category'] or p['name']}",
                             "Emergency" if p["type"]=="Emergency" else "Normal")
            if row["sent"] is None:
                self.store._event(db,"Echo Link",f"{p['type']} report queued · {rid[:8]} · {recipient}")
            contact = self.store._read(db, "echo_contact", {}) if recipient == "control" else {}
            db.execute("""UPDATE echo_reports SET sent=?, intended=? WHERE id=? AND sent IS NULL""",
                       (time.time(), contact.get("device"), rid))

    def monitor(self, identity=None):
        """Run on the shared application loop. Opening and finalizing an interval are atomic."""
        now = time.time()
        control = identity and identity["channel"] == "control"
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            old = self.store._read(db, "echo_contact", {})
            if old and control and old['device'] != identity['id']:
                if db.execute("SELECT 1 FROM devices WHERE id=?", (old['device'],)).fetchone():
                    control = False
            active = db.execute("SELECT * FROM echo_outages WHERE restored IS NULL").fetchone()
            elapsed = self.elapsed(old,now)
            if old and not active and (elapsed >= self.timeout or elapsed < 0):
                oid = uuid.uuid4().hex
                db.execute("INSERT INTO echo_outages VALUES(?,?,?,NULL,?,NULL)",(oid,old["at"],old["event"],old["device"]))
                self.store._event(db,"Echo Link","Endpoint disconnected · blackout started")
                active = db.execute("SELECT * FROM echo_outages WHERE id=?", (oid,)).fetchone()
            if not control:
                return
            if active:
                p = self.snapshot("Recovery")
                events = [dict(r) for r in db.execute("SELECT * FROM events WHERE id>? ORDER BY id",(active["first_event"],))]
                complete = bool(events and events[0]["id"] == active["first_event"]+1
                                and now >= active["started"] and old.get("process")==self.process_id)
                relevant = {"Mission", "Procedure", "Navigation", "Resources", "Contingency", "Echo Link"}
                events = [event for event in events if event["category"] in relevant]
                duration = elapsed
                if abs((now-active["started"])-duration) > 2:
                    complete = False
                p.update(outage_id=active["id"], started=active["started"], restored=now,
                         duration_seconds=duration if duration>=0 else None, events=events,
                         event_counts=dict(Counter(event["category"] for event in events)),
                         history_complete=complete)
                p["communication"] = "Mission Control reconnected"
                rid = p["id"]
                db.execute("INSERT INTO echo_reports VALUES(?,?,?,?,?)",(rid,"handheld",json.dumps(p),now,identity["id"]))
                self.store._send(db,rid,"handheld","handheld","control",f"Blackout recovery · {p['mission']}","Normal")
                db.execute("UPDATE echo_outages SET restored=?,report=? WHERE id=?", (now,rid,active["id"]))
                self.store._event(db,"Echo Link","Communication restored · recovery report generated "+rid[:8])
            if not old or active:
                self.store._event(db,"Echo Link","Mission Control endpoint connected")
            event = db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
            self.store._write(db,"echo_contact",dict(device=identity["id"],at=now,event=event,process=self.process_id,monotonic=time.monotonic()))

    def recovery(self):
        with self.store.transaction() as db:
            row = db.execute("""SELECT packet FROM echo_outages JOIN echo_reports ON report=echo_reports.id
                ORDER BY echo_outages.rowid DESC LIMIT 1""").fetchone()
            return json.loads(row[0]) if row else None

    def attach_recovery(self):
        packet = self.recovery()
        if not packet:
            raise ValueError("No recovery available.")
        packet["attached_report"] = packet["id"]
        packet["id"] = uuid.uuid4().hex
        with self.store.transaction() as db:
            db.execute("INSERT INTO echo_reports VALUES(?,?,?,NULL,NULL)",
                       (packet["id"],"handheld",json.dumps(packet)))
        return packet

    def resend(self):
        p = self.recovery()
        if not p:
            raise ValueError("No recovery report available.")
        with self.store.transaction() as db:
            db.execute("DELETE FROM echo_attempts WHERE id=? AND EXISTS(SELECT 1 FROM messages WHERE id=? AND acknowledged IS NULL)", (p['id'],p['id']))
        return p
