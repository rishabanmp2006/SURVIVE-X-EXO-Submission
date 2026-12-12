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

import navigation as nav
from app import PygameDisplayAdapter, SURVIVEXApp, Screen
from exo_web import MissionControl


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _Sensors:
    def __init__(self, lat=12.8452, lon=77.6602):
        self._gps = nav.GPSReading(
            lat,
            lon,
            timestamp=time.time(),
            has_fix=True,
            accuracy_m=5.0,
            sensor_mode=nav.SensorMode.LIVE_GNSS,
            provenance="TEST_GNSS",
        )
        self._compass = nav.CompassReading(magnetic_heading_deg=35.0, timestamp=time.time())

    def gps(self):
        return self._gps

    def compass(self):
        return self._compass

    def read_gps(self):
        return self._gps

    def read_compass(self):
        return self._compass

    def read_all(self):
        return self._gps, self._compass

    def experimental_heading(self):
        return None

    def close(self):
        pass


class MissionLifecycleIntegrationTests(unittest.TestCase):
    def test_full_lifecycle_replacement_isolation_and_unload(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            sensors = _Sensors()
            ui = SURVIVEXApp(
                storage_path=str(tdir / "waypoints.json"),
                db_path=None,
                live_sensors=sensors,
                handheld=True,
                pin_path=str(tdir / "pin.json"),
                clean_mission=True,
            )
            disp = PygameDisplayAdapter(scale=1)
            port = _free_port()
            mc = MissionControl(ui, port=port, host="127.0.0.1", pair_socket=tdir / "pair.sock")
            mc.start()
            ui.mission_control = mc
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

                st, _ = req("/api/pair", {"code": mc.pairing.issue(), "label": "ops", "role": "control"})
                self.assertEqual(st, 200)

                # 1. Verify clean state: no active mission, general features still usable
                self.assertFalse(ui.mission_mgr.has_active_mission)
                st, ov0 = req("/api/overview")
                self.assertEqual(st, 200)
                self.assertEqual(ov0["mission"]["title"], "No active mission")
                self.assertGreaterEqual(len(ui.radar.search("Bengaluru", ui.radar.snapshot()["position"])), 1)

                # 2. Upload & deploy Mission ALPHA-01
                st, doc_a = req(
                    "/api/documents/extract?filename=alpha_ops.txt",
                    raw=b"ALPHA MISSION BRIEF\n\nComms\nAlpha callsign is FALCON-7 on 145.50 MHz.\nRequired suit: MK-IV-ALPHA.\n",
                )
                self.assertEqual(st, 200)
                bundle_a = {
                    "mission": {
                        "mission_id": "ALPHA-01",
                        "title": "Alpha Ridge Survey",
                        "description": "Alpha test mission",
                        "base_waypoint_id": "ALPHA-BASE",
                        "objectives": ["Verify FALCON-7 telemetry"],
                        "phases": [{"phase_id": "P1", "title": "Surface"}],
                        "waypoints": [{"waypoint_id": "ALPHA-BASE", "name": "Alpha Base", "lunar_lat": 12.845, "lunar_lon": 77.661}],
                        "tasks": [{"task_id": "A-T1", "title": "Check FALCON-7", "instructions": "Check 145.50 MHz.", "phase_id": "P1", "status": "pending", "waypoint_id": "ALPHA-BASE"}],
                        "contingency_procedures": [
                            {
                                "contingency_id": "PROC-ALPHA-PWR",
                                "title": "Alpha Power Bus Reset",
                                "trigger_condition": "Power bus drop or equipment fault",
                                "steps": ["Switch to bus B", "Confirm 28V nominal"],
                                "doc_refs": [doc_a["doc_id"]],
                            }
                        ],
                        "resource_config": {
                            "oxygen": {"capacity": 400, "rate": 20, "warning": 25, "critical": 10},
                            "power": {"capacity": 600, "rate": 50, "warning": 25, "critical": 10},
                        },
                    },
                    "documents": [doc_a],
                }
                st, saved_a = req("/api/missions", {"bundle": bundle_a, "expected": None})
                self.assertEqual(st, 200)
                st, _ = req("/api/missions/ALPHA-01/activate", {"checksum": saved_a["checksum"], "reviewed": True, "approved": False})
                self.assertEqual(st, 200)

                # Verify Mission AI, Resource Guard, Navigation waypoints, AEGIS procedures, ECHO, Black Box, Mission Control
                ui.mission_messages.clear()
                self.assertTrue(ui.ask_mission_ai("What is the Alpha callsign?"))
                self.assertIn("FALCON-7", ui.mission_messages[-1][1])

                res_a = ui.systems.resources("ALPHA-01", config=ui.mission_mgr.package.get("resource_config"))
                self.assertEqual(res_a["readings"]["oxygen"]["configuration"]["capacity"], 400)
                self.assertEqual(res_a["readings"]["power"]["configuration"]["capacity"], 600)

                self.assertEqual(ui.mission_mgr.package["waypoints"][0]["waypoint_id"], "ALPHA-BASE")

                matched_a = ui.mission_mgr.match_procedures("power bus drop equipment fault")
                self.assertIsNotNone(matched_a["top"])
                self.assertEqual(matched_a["top"]["contingency_id"], "PROC-ALPHA-PWR")

                pkt_a = mc.echo_link.preview("handheld", "Mission status")
                self.assertEqual(pkt_a["mission"], "ALPHA-01")

                st, ov_a = req("/api/overview")
                self.assertEqual(ov_a["mission"]["mission_id"], "ALPHA-01")

                # 3. Unresolved incident blocks mission replacement until closed
                ui.aegis.flag_anomaly("EQUIPMENT_FAULT", "Alpha bus drop", severity="HIGH", is_simulated=True)
                ui.aegis.verify_incident()
                self.assertEqual(ui.aegis.evaluate()["incident_id"], ui.systems.get("incident")["id"])

                st, doc_b = req(
                    "/api/documents/extract?filename=beta_ops.txt",
                    raw=b"BETA CRATER BRIEF\n\nComms\nBeta callsign is EAGLE-9 on 433.25 MHz.\nRequired rover: ROVER-B2.\n",
                )
                self.assertEqual(st, 200)
                bundle_b = {
                    "mission": {
                        "mission_id": "BETA-02",
                        "title": "Beta Crater Traverse",
                        "description": "Beta replacement mission",
                        "base_waypoint_id": "BETA-BASE",
                        "objectives": ["Verify EAGLE-9 telemetry"],
                        "phases": [{"phase_id": "P1", "title": "Traverse"}],
                        "waypoints": [{"waypoint_id": "BETA-BASE", "name": "Beta Base", "lunar_lat": 12.801, "lunar_lon": 77.704}],
                        "tasks": [{"task_id": "B-T1", "title": "Check EAGLE-9", "instructions": "Check 433.25 MHz.", "phase_id": "P1", "status": "pending", "waypoint_id": "BETA-BASE"}],
                        "contingency_procedures": [
                            {
                                "contingency_id": "PROC-BETA-NAV",
                                "title": "Beta Inertial Fallback",
                                "trigger_condition": "GPS loss or navigation fault",
                                "steps": ["Switch to inertial heading", "Hold position"],
                                "doc_refs": [doc_b["doc_id"]],
                            }
                        ],
                        "resource_config": {
                            "oxygen": {"capacity": 250, "rate": 25, "warning": 30, "critical": 15},
                        },
                    },
                    "documents": [doc_b],
                }
                st, saved_b = req("/api/missions", {"bundle": bundle_b, "expected": None})
                self.assertEqual(st, 200)
                st, blocked = req("/api/missions/BETA-02/activate", {"checksum": saved_b["checksum"], "reviewed": True, "approved": False})
                self.assertEqual(st, 400)
                self.assertIn("Close the active incident", blocked["detail"])

                # Resolve incident, then replace ALPHA-01 with BETA-02
                ui.aegis.resolve_incident()
                st, act_b = req("/api/missions/BETA-02/activate", {"checksum": saved_b["checksum"], "reviewed": True, "approved": False})
                self.assertEqual(st, 200)
                self.assertEqual(ui.mission_mgr.active_mission_id, "BETA-02")

                # 4. Verify zero contamination from ALPHA-01
                ui.mission_messages.clear()
                self.assertTrue(ui.ask_mission_ai("What is the Alpha callsign FALCON-7?"))
                self.assertIn("No supporting information found", ui.mission_messages[-1][1])

                ui.mission_messages.clear()
                self.assertTrue(ui.ask_mission_ai("What is the Beta callsign?"))
                self.assertIn("EAGLE-9", ui.mission_messages[-1][1])

                res_b = ui.systems.resources("BETA-02", config=ui.mission_mgr.package.get("resource_config"))
                self.assertEqual(res_b["readings"]["oxygen"]["configuration"]["capacity"], 250)
                self.assertNotIn("capacity", res_b["readings"]["power"]["configuration"])
                self.assertEqual(ui.mission_mgr.package["waypoints"][0]["waypoint_id"], "BETA-BASE")

                # Black Box preserves previous ALPHA-01 history
                all_events = ui.systems.events(limit=100)
                self.assertTrue(any("ALPHA-01" in e["detail"] for e in all_events))
                self.assertTrue(any("BETA-02" in e["detail"] for e in all_events))

                # Handheld screens render cleanly with BETA-02
                for scr in (Screen.MISSION_AI, Screen.RESOURCE_GUARD, Screen.CONTINGENCY, Screen.BLACK_BOX):
                    ui.handheld.go(scr)
                    ui.render(disp)
            finally:
                stop_pump.set()
                pt.join(timeout=1)

            # 5. Restart persistence & safe unload
            ui2 = SURVIVEXApp(
                storage_path=str(tdir / "waypoints.json"),
                db_path=None,
                live_sensors=sensors,
                handheld=True,
                pin_path=str(tdir / "pin.json"),
                clean_mission=True,
            )
            self.assertEqual(ui2.mission_mgr.active_mission_id, "BETA-02")
            ui2.mission_messages.clear()
            self.assertTrue(ui2.ask_mission_ai("What is ROVER-B2?"))
            self.assertIn("ROVER-B2", ui2.mission_messages[-1][1])

            cleared = ui2.catalog.clear_active()
            self.assertFalse(cleared.has_active_mission)
            self.assertEqual(cleared.snapshot()["title"], "No active mission")
