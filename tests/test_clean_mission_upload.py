import json
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

from app import PygameDisplayAdapter, SURVIVEXApp, Screen
from exo_web import MissionControl


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _make_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offs = [0]
    for obj in objs:
        offs.append(len(out))
        out.extend(obj)
    xref_off = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin1"))
    for off in offs[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin1"))
    out.extend(f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_off}\n%%EOF\n".encode("latin1"))
    return bytes(out)


class CleanMissionUploadTests(unittest.TestCase):
    def test_clean_state_upload_activate_isolation_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            ui = SURVIVEXApp(
                storage_path=str(tdir / "waypoints.json"),
                db_path=None,
                handheld=True,
                pin_path=str(tdir / "pin.json"),
                clean_mission=True,
            )
            self.assertFalse(ui.mission_mgr.has_active_mission)
            self.assertEqual(ui.mission_mgr.active_mission_id, "")
            self.assertEqual(ui.mission_mgr.snapshot()["title"], "No active mission")
            self.assertEqual(ui.mission_mgr.documents, [])
            self.assertTrue(ui.ask_mission_ai("What is our frequency?"))
            self.assertIn("No active mission", ui.mission_messages[-1][1])

            disp = PygameDisplayAdapter(scale=1)
            ui.handheld.go(Screen.MISSION_AI)
            ui.handheld.page = 1
            ui.render(disp)

            port = _free_port()
            mc = MissionControl(ui, port=port, host="127.0.0.1", pair_socket=tdir / "pair.sock")
            mc.start()
            stop_pump = threading.Event()
            pt = threading.Thread(
                target=lambda: [(mc.runtime.tick(), time.sleep(0.01)) for _ in iter(stop_pump.is_set, True)],
                daemon=True,
            )
            pt.start()
            try:
                for _ in range(50):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=0.5):
                            break
                    except Exception:
                        time.sleep(0.05)

                opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

                def req(path, body=None, raw=None):
                    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
                    headers = {"Origin": f"http://127.0.0.1:{port}", "X-EXO-Request": "1"}
                    if body is not None:
                        headers["Content-Type"] = "application/json"
                    r = urllib.request.Request(
                        f"http://127.0.0.1:{port}{path}",
                        data=data,
                        headers=headers,
                        method="POST" if data is not None else "GET",
                    )
                    try:
                        with opener.open(r, timeout=5) as resp:
                            return resp.status, json.loads(resp.read().decode())
                    except urllib.error.HTTPError as exc:
                        return exc.code, json.loads(exc.read().decode())

                st, _ = req("/api/pair", {"code": mc.pairing.issue(), "label": "tester", "role": "control"})
                self.assertEqual(st, 200)

                txt_bytes = (
                    b"KESTREL MISSION BRIEF\n\nPrimary Relay\n"
                    b"The emergency relay frequency at Kestrel Ridge is 42.7 MHz.\n"
                    b"Secondary beacon code is KR-904.\n"
                )
                st, txt_doc = req("/api/documents/extract?filename=kestrel_brief.txt", raw=txt_bytes)
                self.assertEqual(st, 200)

                pdf_bytes = _make_pdf("Kestrel Ridge shelter power limit is 480 Wh.")
                st, pdf_doc = req("/api/documents/extract?filename=kestrel_power.pdf", raw=pdf_bytes)
                self.assertEqual(st, 200)

                st, _ = req("/api/documents/extract?filename=notes.docx", raw=b"PK\x03\x04fake-docx")
                self.assertEqual(st, 400)

                bundle = {
                    "mission": {
                        "mission_id": "KESTREL-01",
                        "title": "Kestrel Ridge Survey",
                        "description": "Clean upload verification mission",
                        "base_waypoint_id": "KR-BASE",
                        "objectives": ["Verify 42.7 MHz relay at Kestrel Ridge"],
                        "phases": [{"phase_id": "OPS", "title": "Surface Ops"}],
                        "waypoints": [{"waypoint_id": "KR-BASE", "name": "Kestrel Base", "lunar_lat": 12.90, "lunar_lon": 77.60}],
                        "tasks": [{"task_id": "KR-T1", "title": "Check Kestrel relay", "instructions": "Verify 42.7 MHz relay.", "phase_id": "OPS", "status": "pending"}],
                        "contingency_procedures": [],
                    },
                    "documents": [txt_doc, pdf_doc],
                }
                st, saved = req("/api/missions", {"bundle": bundle, "expected": None})
                self.assertEqual(st, 200)
                checksum = saved["checksum"]
                st, val = req("/api/missions/validate", {"bundle": bundle})
                self.assertEqual(st, 200)
                self.assertEqual(val["checksum"], checksum)
                st, _ = req("/api/missions/KESTREL-01/activate", {"checksum": checksum, "reviewed": True, "approved": False})
                self.assertEqual(st, 200)
                self.assertTrue(ui.mission_mgr.has_active_mission)
                self.assertEqual(ui.mission_mgr.active_mission_id, "KESTREL-01")

                ui.mission_messages.clear()
                self.assertTrue(ui.ask_mission_ai("What is the emergency relay frequency at Kestrel Ridge?"))
                self.assertIn("42.7 MHz", ui.mission_messages[-1][1])
                self.assertIn(txt_doc["doc_id"], ui.mission_messages[-1][1])

                ui.mission_messages.clear()
                self.assertTrue(ui.ask_mission_ai("What is the shelter power limit?"))
                self.assertIn("480 Wh", ui.mission_messages[-1][1])
                self.assertIn(pdf_doc["doc_id"], ui.mission_messages[-1][1])

                ui.mission_messages.clear()
                self.assertTrue(ui.ask_mission_ai("What is SXP-01 survey equipment?"))
                self.assertIn("No supporting information found", ui.mission_messages[-1][1])

                st, _ = req("/api/missions/clear", {})
                self.assertEqual(st, 200)
                self.assertFalse(ui.mission_mgr.has_active_mission)

                st, _ = req("/api/missions/KESTREL-01/activate", {"checksum": checksum, "reviewed": True, "approved": False})
                self.assertEqual(st, 200)
            finally:
                stop_pump.set()
                pt.join(timeout=1)

            ui2 = SURVIVEXApp(
                storage_path=str(tdir / "waypoints.json"),
                db_path=None,
                handheld=True,
                pin_path=str(tdir / "pin.json"),
                clean_mission=True,
            )
            self.assertTrue(ui2.mission_mgr.has_active_mission)
            self.assertEqual(ui2.mission_mgr.active_mission_id, "KESTREL-01")
            self.assertEqual(len(ui2.mission_mgr.documents), 2)
            ui2.mission_messages.clear()
            self.assertTrue(ui2.ask_mission_ai("What is the beacon code at Kestrel Ridge?"))
            self.assertIn("KR-904", ui2.mission_messages[-1][1])
