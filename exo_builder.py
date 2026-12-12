"""Mission draft validation, document extraction, review, and activation."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import uuid

from exo_mission import DEFAULT_MISSION_DOCS_PATH, DEFAULT_MISSION_PATH, MissionManager
from exo_systems import RESOURCES, point, resource_reading

MAX_UPLOAD = 4 * 1024 * 1024
MAX_MISSION = 2 * 1024 * 1024
ID_PATTERN = re.compile(r"[A-Z0-9][A-Z0-9_-]{0,63}")


def identifier(value):
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValueError("IDs must use uppercase letters, digits, underscores or hyphens (1–64 characters).")
    return value


def string(value, limit=8000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError(f"Expected nonempty text of up to {limit} characters.")
    return value


def items(value, limit=100):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"Expected a list containing at most {limit} entries.")
    return value


def record(value):
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")
    return value


def index(values, key, limit=100):
    result = {}
    for value in items(values, limit):
        entry = record(value)
        label = identifier(entry.get(key))
        if label in result:
            raise ValueError(f"Duplicate ID {label}.")
        result[label] = entry
    return result


def references(values, choices, label):
    for value in items(values):
        if identifier(value) not in choices:
            raise ValueError(f"{label} references unknown ID {value}.")


def verify_training(bundle):
    import base64
    import subprocess
    from tempfile import NamedTemporaryFile
    payload = dict(bundle)
    signature = payload.pop("training_signature", None)
    if not isinstance(signature, str) or len(signature) > 512:
        raise ValueError("Missing training signature. Import the original JSON.")
    raw = json.dumps(payload, sort_keys=True, separators=(",",":")).encode()
    with NamedTemporaryFile() as tmp:
        tmp.write(base64.b64decode(signature, validate=True))
        tmp.flush()
        check = subprocess.run(["openssl","dgst","-sha256","-verify",
                                str(Path(__file__).with_name("training.pem")),
                                "-signature",tmp.name],input=raw,capture_output=True,timeout=5)
        if check.returncode:
            raise ValueError("Training signature mismatch. Import the unchanged package.")


def validate(bundle):
    bundle = record(bundle)
    package = record(bundle.get("mission"))
    encoded = json.dumps(bundle, ensure_ascii=False, allow_nan=False)
    if len(encoded.encode()) > MAX_MISSION:
        raise ValueError("Mission including document text exceeds 2 MiB.")
    identifier(package.get("mission_id"))
    if "training_signature" in bundle or package["mission_id"] == "LUNA-07":
        verify_training(bundle)
    if package.get("schema_version", "exo-mission-v2") != "exo-mission-v2":
        raise ValueError("Unsupported mission schema.")
    if type(package.get("revision", 1)) is not int or package.get("revision", 1) < 1:
        raise ValueError("Revision must be a positive integer.")
    string(package.get("title"), 120)
    for key in ("description", "safety_notice", "version"):
        if key in package:
            string(package[key])
    for key in ("objectives", "required_equipment"):
        for value in items(package.get(key, [])):
            string(value, 500)
    documents = index(bundle.get("documents", []), "doc_id", 30)
    for doc in documents.values():
        string(doc.get("title"), 180)
        for section in items(doc.get("sections", []), 150):
            string(record(section).get("body"), 12000)
            string(section.get("heading"), 180)
    phases = index(package.get("phases", []), "phase_id", 30)
    for phase in phases.values():
        string(phase.get("title"), 120)
    points = index(package.get("waypoints", []), "waypoint_id")
    for item in points.values():
        point(item.get("name"), item.get("lunar_lat"), item.get("lunar_lon"))
    if package.get("base_waypoint_id"):
        references([package["base_waypoint_id"]], points, "Mission base")
    procedures = index(package.get("contingency_procedures", []), "contingency_id", 40)
    for procedure in procedures.values():
        string(procedure.get("title"), 120)
        string(procedure.get("trigger_condition"), 1000)
        steps = items(procedure.get("steps", []), 50)
        if not steps:
            raise ValueError("Each procedure needs at least one reviewed step.")
        for step in steps:
            string(step, 1000)
        references(procedure.get("doc_refs", []), documents, "Procedure source")
    tasks = index(package.get("tasks", []), "task_id", 200)
    deps = {}
    for tid, task in tasks.items():
        string(task.get("title"), 120)
        string(task.get("instructions"))
        references([task.get("phase_id")], phases, "Task phase")
        for key in ("prerequisites", "any_prerequisite_of"):
            references(task.get(key, []), tasks, key)
        references(task.get("doc_refs", []), documents, "Task source")
        if task.get("waypoint_id"):
            references([task["waypoint_id"]], points, "Task waypoint")
        outcomes = items(task.get("expected_outcomes", []), 25)
        for outcome in outcomes:
            identifier(outcome)
        for entry in items(task.get("required_equipment", [])):
            string(entry, 500)
        if task.get("contingency_id"):
            references([task["contingency_id"]], procedures, "Task procedure")
        cond = record(task.get("activation_condition") or {})
        sources = [cond.get("task_id")] if cond else []
        references(sources, tasks, "Activation condition")
        if cond and identifier(cond.get("outcome")) not in tasks[sources[0]].get("expected_outcomes", []):
            raise ValueError(f"Unknown activation outcome for {tid}.")
        deps[tid] = set(task.get("prerequisites", []) + task.get("any_prerequisite_of", []) + sources)
        for rule in items(task.get("conditional_rules", []), 25):
            rule = record(rule)
            if identifier(rule.get("when_outcome")) not in outcomes:
                raise ValueError(f"Unknown conditional outcome for {tid}.")
            for key in ("mark_not_applicable_tasks", "keep_locked_tasks"):
                references(rule.get(key, []), tasks, key)
            if rule.get("activate_contingency_id"):
                references([rule["activate_contingency_id"]], procedures, "Conditional procedure")
    pending = dict(deps)
    while pending:
        roots = {tid for tid, dependencies in pending.items() if not dependencies}
        if not roots:
            raise ValueError("Mission task prerequisites contain a cycle.")
        pending = {tid: dependencies - roots for tid, dependencies in pending.items() if tid not in roots}
    for kind, config in record(package.get("resource_config", {})).items():
        config = record(config)
        if kind not in RESOURCES:
            raise ValueError("Unknown resource configuration.")
        resource_reading(kind, 0, config.get("capacity"), config.get("rate"),
                         RESOURCES[kind][0], "Manual", config.get("warning", 25), config.get("critical", 10))
    return sha256(json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def extract_document(filename, raw):
    if (not isinstance(filename, str) or len(filename) > 140 or filename.startswith(".")
            or re.search(r'[/\\:\x00-\x1f]', filename)):
        raise ValueError("Use a plain .pdf or .txt filename.")
    if not raw or len(raw) > MAX_UPLOAD:
        raise ValueError("Documents must contain data and fit within 4 MiB.")
    suffix = Path(filename).suffix.lower()
    if suffix in (".txt", ".md"):
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ValueError("TXT files must use UTF-8.") from exc
        pages = [("Text", text)]
    elif suffix == ".pdf":
        if not raw.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF signature.")
        from pypdf import PdfReader
        try:
            pdf = PdfReader(BytesIO(raw))
            if pdf.is_encrypted or len(pdf.pages) > 60:
                raise ValueError("PDF must be unencrypted and have at most 60 pages.")
            pages = []
            total = 0
            for number, page in enumerate(pdf.pages, 1):
                contents = page.get_contents()
                if contents and len(contents.get_data()) > 4 * 1024 * 1024:
                    raise ValueError("PDF page exceeds extraction limit.")
                text = page.extract_text() or ""
                total += len(text)
                if total > 120_000:
                    raise ValueError("Document exceeds 120,000 extracted characters.")
                pages.append((f"Page {number}", text))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Unreadable PDF.") from exc
    else:
        raise ValueError("Upload a PDF or UTF-8 TXT document.")
    if sum(len(text) for _, text in pages) > 120_000:
        raise ValueError("Document exceeds 120,000 extracted characters.")
    sections = []
    for label, text in pages:
        text = "".join(c for c in text if c in "\t\n" or ord(c) >= 32).strip()
        for offset in range(0, len(text), 1000):
            body = text[offset:offset + 1120].strip()
            if body:
                heading = label if offset == 0 else f"{label} · part {offset // 1000 + 1}"
                sections.append(dict(heading=heading, body=body))
    if not sections:
        raise ValueError("No extractable text. Scanned PDFs need OCR before import.")
    return dict(doc_id="DOC-" + uuid.uuid4().hex[:16].upper(), title=filename,
                version="1", trust="reference", sections=sections)


class MissionCatalog:
    def __init__(self, store, directory, *, seed_baseline: bool = True):
        self.store = store
        self.directory = Path(directory)
        self.seed_baseline = seed_baseline
        with store.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS mission_catalog (
                id TEXT PRIMARY KEY, draft TEXT NOT NULL, approved TEXT
            )""")
            if seed_baseline:
                db.execute("BEGIN IMMEDIATE")
                baseline = dict(mission=json.loads(DEFAULT_MISSION_PATH.read_text()),
                                documents=json.loads(DEFAULT_MISSION_DOCS_PATH.read_text())["documents"])
                data = json.dumps(baseline)
                db.execute("INSERT OR IGNORE INTO mission_catalog VALUES ('LUNA-01', ?, ?)", (data, data))

    def list(self):
        with self.store.transaction() as db:
            return [dict(id=r["id"], title=json.loads(r["draft"])["mission"]["title"], approved=bool(r["approved"]))
                    for r in db.execute("SELECT * FROM mission_catalog ORDER BY id")]

    def draft(self, mid):
        return self._get(mid, "draft")

    def approved(self, mid):
        return self._get(mid, "approved")

    def _get(self, mid, field):
        with self.store.transaction() as db:
            row = db.execute("SELECT draft, approved FROM mission_catalog WHERE id=?", (identifier(mid),)).fetchone()
        if not row or row[field] is None:
            raise ValueError("Mission version does not exist.")
        return json.loads(row[field])

    def save(self, bundle, expected):
        checksum = validate(bundle)
        mid = bundle["mission"]["mission_id"]
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT draft FROM mission_catalog WHERE id=?", (mid,)).fetchone()
            if previous and validate(json.loads(previous[0])) != expected:
                raise ValueError("This mission ID already exists or its draft changed. Reload to edit it.")
            if expected and not previous:
                raise ValueError("Draft no longer exists.")
            db.execute("""INSERT INTO mission_catalog(id,draft) VALUES (?, ?)
                          ON CONFLICT(id) DO UPDATE SET draft=excluded.draft""", (mid, json.dumps(bundle)))
            self.store._event(db, "Mission", f"Draft saved for {mid}")
        return checksum

    def activate(self, mid, reviewed, preserve_existing=False):
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self.store._read(db, "incident")
            active_mid = self.store._read(db, "active_mission")
            if current and not current["closed_at"] and active_mid:
                raise ValueError("Close the active incident before switching missions.")
            row = db.execute("SELECT draft, approved FROM mission_catalog WHERE id=?", (identifier(mid),)).fetchone()
            if not row:
                raise ValueError("Mission draft does not exist.")
            payload = row["approved"] if preserve_existing else row["draft"]
            if payload is None:
                raise ValueError("Review and activate the draft first.")
            bundle = json.loads(payload)
            if validate(bundle) != reviewed:
                raise ValueError("Review the current mission content before activation.")
            manager = self.manager(bundle)
            db.execute("UPDATE mission_catalog SET approved=? WHERE id=?", (payload, mid))
            self.store._write(db, "active_mission", mid)
            self.store._event(db, "Mission", f"Mission activated: {mid}")
        return manager

    def clear_active(self):
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            self.store._write(db, "active_mission", "")
            self.store._event(db, "Mission", "Active mission cleared (No active mission)")
        return MissionManager.empty(self.directory / "exo_mission_state.json")

    def manager(self, bundle=None):
        if bundle is None:
            with self.store.transaction() as db:
                default_mid = "LUNA-01" if self.seed_baseline else ""
                mid = self.store._read(db, "active_mission", default_mid)
                if not mid:
                    return MissionManager.empty(self.directory / "exo_mission_state.json")
                row = db.execute("SELECT approved FROM mission_catalog WHERE id=?", (mid,)).fetchone()
                if not row or not row[0]:
                    return MissionManager.empty(self.directory / "exo_mission_state.json")
            bundle = json.loads(row[0])
        mid = identifier(bundle["mission"]["mission_id"])
        validate(bundle)
        progress = "exo_mission_state.json" if mid == "LUNA-01" else f"exo_progress_{mid}.json"
        return MissionManager(state_path=self.directory / progress, bundle=bundle)
