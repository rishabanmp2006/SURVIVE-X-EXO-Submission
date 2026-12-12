"""Temporary handheld pairing and persistent, revocable browser identities."""
import hashlib
import hmac
import re
import secrets
import threading
import time
import uuid

COOKIE = "exo_session"
ENDPOINTS = ("crew", "control")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Pairing:
    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.code = None
        self.expires = 0
        self.attempts = 0
        self.channel = None
        self.recent_attempts = []
        self.invites = {}
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS browser_endpoints (
                device_id TEXT PRIMARY KEY, endpoint TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS browser_handoffs (
                token_hash TEXT PRIMARY KEY, device_id TEXT NOT NULL UNIQUE,
                expires REAL NOT NULL
            )""")

    def issue(self, channel="control"):
        if channel not in {"control", "crew"}:
            raise ValueError("Select Control or Crew.")
        with self.lock:
            self.code = f"{secrets.randbelow(100_000_000):08d}"
            self.channel = channel
            self.expires = time.monotonic() + 120
            self.attempts = 0
            return self.code

    def invite(self, endpoint):
        if endpoint not in ENDPOINTS:
            raise ValueError("Choose Crew or Mission Control.")
        key = secrets.token_urlsafe(12)
        with self.lock:
            self.invites[endpoint] = (digest(key), time.monotonic()+120)
        return key

    def accept(self, key):
        if not isinstance(key,str) or len(key)!=16:
            raise ValueError("Invalid invitation.")
        with self.lock:
            endpoint = next((e for e,(hashed,expires) in self.invites.items()
                             if expires>time.monotonic() and hmac.compare_digest(digest(key),hashed)),None)
            if not endpoint:
                raise ValueError("Invitation used or expired. Request a new handheld invitation.")
            token, uid = secrets.token_urlsafe(32), uuid.uuid4().hex
            with self.store.transaction() as db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT count(*) FROM devices").fetchone()[0]>=30:
                    raise ValueError("Revoke an old browser to free a slot.")
                db.execute("INSERT INTO devices VALUES(?,?,?,?,?)",(uid,endpoint.title()+" "+uid[:4],"guest",digest(token),time.time()))
                db.execute("INSERT INTO browser_endpoints VALUES(?,?)",(uid,endpoint))
            del self.invites[endpoint]
        return token,self.authenticate(token)

    def current_code(self):
        with self.lock:
            return self.code if time.monotonic() < self.expires else None

    def pair(self, code, name=None, endpoint=None):
        if endpoint is not None and endpoint not in ENDPOINTS:
            raise ValueError("Choose Crew or Mission Control.")
        if not isinstance(code, str) or not re.fullmatch(r"[0-9]{8}", code):
            raise ValueError("Enter the eight digits shown on the handheld.")
        with self.lock:
            now = time.monotonic()
            self.recent_attempts = [stamp for stamp in self.recent_attempts if now - stamp < 60]
            if len(self.recent_attempts) >= 12:
                raise ValueError("Too many attempts. Wait one minute and issue a fresh code.")
            self.recent_attempts.append(now)
            if not self.code or now >= self.expires or self.attempts >= 5:
                raise ValueError("Pairing inactive. Generate a fresh handheld code.")
            self.attempts += 1
            if not hmac.compare_digest(self.code, code):
                raise ValueError("Pairing code incorrect.")
            token = secrets.token_urlsafe(32)
            identifier = uuid.uuid4().hex
            name = name.strip() if isinstance(name, str) and 1 <= len(name.strip()) <= 50 and name.isprintable() else None
            device = dict(id=identifier, name=name or f"Browser {identifier[:4].upper()}",
                          channel=endpoint or self.channel, can_manage=self.channel == "control")
            with self.store.transaction() as db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT count(*) FROM devices").fetchone()[0] >= 30:
                    raise ValueError("Paired device limit reached.")
                db.execute("INSERT INTO devices(id,name,channel,token_hash,last_seen) VALUES(?,?,?,?,?)",
                           (identifier, device["name"], self.channel, digest(token), time.time()))
                db.execute("INSERT INTO browser_endpoints VALUES (?,?)", (identifier, device["channel"]))
                self.store._event(db, "System", f"{device['channel'].title()} browser paired")
            self.code = None
            return token, device

    def authenticate(self, token):
        if not token or not re.fullmatch(r"[0-9A-Za-z_-]{43}", token):
            return None
        with self.store.transaction() as db:
            row = db.execute("""SELECT id, name, COALESCE(endpoint, channel) AS channel,
                             last_seen, devices.channel='guest' AS guest, devices.channel='control' AS can_manage
                             FROM devices LEFT JOIN browser_endpoints ON id=device_id
                             WHERE token_hash=?""",
                             (digest(token),)).fetchone()
            now = time.time()
            if row and (not row["last_seen"] or not 0 <= now - row["last_seen"] < 10):
                db.execute("UPDATE devices SET last_seen=? WHERE id=?", (now, row["id"]))
            return dict(row) if row else None

    def select_endpoint(self, device_id, endpoint):
        if endpoint not in ENDPOINTS:
            raise ValueError("Choose Crew or Mission Control.")
        with self.store.transaction() as db:
            db.execute("""INSERT OR REPLACE INTO browser_endpoints
                SELECT id, ? FROM devices WHERE id=?""", (endpoint, device_id))

    def issue_handoff(self, device_id):
        key = secrets.token_urlsafe(32)
        with self.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO browser_handoffs VALUES (?,?,?)",
                       (digest(key), device_id, time.time() + 60))
        return key

    def redeem_handoff(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9A-Za-z_-]{43}", key):
            raise ValueError("Invalid browser handoff.")
        hashed = digest(key)
        token = secrets.token_urlsafe(32)
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT devices.id, name,
                COALESCE(endpoint, devices.channel) AS channel, devices.channel='control' AS can_manage
                FROM browser_handoffs JOIN devices ON devices.id=browser_handoffs.device_id
                LEFT JOIN browser_endpoints ON devices.id=browser_endpoints.device_id
                WHERE browser_handoffs.token_hash=? AND expires BETWEEN ? AND ?""",
                             (hashed, time.time(), time.time() + 60)).fetchone()
            if row is None:
                raise ValueError("Browser handoff expired. Open it again from the paired address.")
            db.execute("DELETE FROM browser_handoffs WHERE token_hash=?", (hashed,))
            db.execute("UPDATE devices SET token_hash=?, last_seen=? WHERE id=?",
                       (digest(token), time.time(), row["id"]))
            return token, dict(row)

    def devices(self):
        with self.store.transaction() as db:
            rows = db.execute("""SELECT id, name, COALESCE(endpoint, channel) AS channel,
                last_seen, devices.channel='guest' AS guest, devices.channel='control' AS can_manage
                FROM devices LEFT JOIN browser_endpoints ON id=device_id ORDER BY name""").fetchall()
        now = time.time()
        return [dict(row, connected=bool(row["last_seen"] and 0 <= now - row["last_seen"] < 25)) for row in rows]

    def revoke(self, device_id):
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("DELETE FROM devices WHERE id=?", (device_id,)).rowcount:
                raise ValueError("Paired device is unavailable.")
            db.execute("DELETE FROM browser_handoffs WHERE device_id=?", (device_id,))
            db.execute("DELETE FROM browser_endpoints WHERE device_id=?", (device_id,))
            self.store._event(db, "System", "Browser pairing revoked")
