import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

import ai_worker
import navigation as nav
from app import PygameDisplayAdapter, SURVIVEXApp, Screen
from exo_systems import MissionSystems
from exo_web import MissionControl


class _Sensors:
    def __init__(self, gps):
        self._gps = gps
        self._compass = nav.CompassReading(magnetic_heading_deg=42.0, timestamp=time.time())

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


class PracticalFeatureTests(unittest.TestCase):
    def test_navigation_bengaluru_search_results_and_degraded_ghost_button(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            now = time.time()
            sensors = _Sensors(
                nav.GPSReading(
                    12.8452,
                    77.6602,
                    timestamp=now,
                    has_fix=True,
                    accuracy_m=6.0,
                    sensor_mode=nav.SensorMode.LIVE_GNSS,
                    provenance="TEST_GNSS",
                )
            )
            ui = SURVIVEXApp(
                storage_path=str(tdir / "waypoints.json"),
                db_path=None,
                live_sensors=sensors,
                handheld=True,
                pin_path=str(tdir / "pin.json"),
                clean_mission=True,
            )
            disp = PygameDisplayAdapter(scale=1)
            ui.radar.change(
                "position",
                {"name": "Electronic City Test", "lat": 12.8452, "lon": 77.6602, "body": "Earth", "source": "Manual"},
            )
            for term in ("Bengaluru", "Electronic City", "Chandapura"):
                results = ui.radar.search(term, ui.radar.snapshot()["position"])
                self.assertGreaterEqual(len(results), 1, f"Missing offline search result for {term}")

            ec_results = ui.radar.search("Electronic City", ui.radar.snapshot()["position"])
            ui.handheld.go(Screen.LUNAR_NAV)
            ui.handheld.exo_results = ec_results
            ui.handheld.radar_search_results = True
            ui.handheld.page = 1
            ui.render(disp)
            # Selecting search result immediately activates target and returns to radar
            ui.handheld.activate(ui.handheld.targets[1][-1])
            self.assertEqual(ui.handheld.page, 0)
            snap = ui.radar.snapshot()
            self.assertIsNotNone(snap["target"])
            self.assertEqual(snap["target"]["name"], "Electronic City")

            # Degraded GPS exposes direct 1-tap Ghost Mode target on radar page 0
            ui.radar.change("sensor", {})
            ui.sensor_mode = nav.SensorMode.LIVE_GNSS
            sensors._gps = nav.GPSReading(
                12.8452,
                77.6602,
                timestamp=now - 600,
                has_fix=False,
                accuracy_m=None,
                sensor_mode=nav.SensorMode.LIVE_GNSS,
                provenance="TEST_GNSS",
            )
            ui.render(disp)
            cmds = [t[-1] for t in ui.handheld.targets]
            self.assertIn("nav", cmds)

    def test_echo_states_quick_replies_dedup_and_restart_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            db_path = tdir / "exo_systems.sqlite"
            store = MissionSystems(db_path)
            msg_id = uuid.uuid4().hex
            store.send(msg_id, "handheld", "handheld", "control", "Copy / All good", "Normal")
            # Idempotent retry with identical payload succeeds without duplicating rows
            store.send(msg_id, "handheld", "handheld", "control", "Copy / All good", "Normal")
            # Conflicting reuse of same message_id fails cleanly
            with self.assertRaises(ValueError):
                store.send(msg_id, "handheld", "handheld", "control", "Different body", "Normal")

            conv = store.conversation("control")
            self.assertEqual(len(conv), 1)
            self.assertIsNone(conv[0]["attempted_at"])
            self.assertEqual(conv[0]["attempts"], 0)
            self.assertIsNone(conv[0]["acknowledged"])

            # Mark as transmitted/offered over transport
            store.offered([msg_id], "control-1", "control")
            conv2 = store.conversation("control")
            self.assertIsNotNone(conv2[0]["attempted_at"])
            self.assertEqual(conv2[0]["attempts"], 1)
            self.assertIsNone(conv2[0]["acknowledged"])

            # Acknowledge receipt
            store.acknowledge(msg_id, "control-1", "control")
            conv3 = store.conversation("control")
            self.assertIsNotNone(conv3[0]["acknowledged"])

            # Restart persistence
            store2 = MissionSystems(db_path)
            conv_restarted = store2.conversation("control")
            self.assertEqual(len(conv_restarted), 1)
            self.assertEqual(conv_restarted[0]["id"], msg_id)

            # Handheld quick reply page 16 + activation with MissionControl running
            ui = SURVIVEXApp(
                storage_path=str(tdir / "waypoints.json"),
                db_path=None,
                handheld=True,
                pin_path=str(tdir / "pin.json"),
                clean_mission=True,
            )
            mc = MissionControl(ui, port=0, host="127.0.0.1", pair_socket=tdir / "pair.sock")
            mc.start()
            ui.mission_control = mc
            disp = PygameDisplayAdapter(scale=1)
            ui.handheld.go(Screen.ECHO_LINK)
            ui.handheld.page = 16
            ui.render(disp)
            cmds = [t[-1] for t in ui.handheld.targets]
            self.assertIn(("exo_quick", "Copy / All good"), cmds)
            ui.handheld.activate(("exo_quick", "Copy / All good"))
            self.assertEqual(ui.handheld.page, 2)
            self.assertEqual(ui.systems.conversation("control")[0]["body"], "Copy / All good")

    def test_knowledge_ai_suggested_questions_and_token_budget(self):
        self.assertLessEqual(ai_worker.EXO_LENGTH_TOKENS["quick"], 40)
        self.assertLessEqual(ai_worker.EXO_LENGTH_TOKENS["balanced"], 64)
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            ui = SURVIVEXApp(
                storage_path=str(tdir / "waypoints.json"),
                db_path=None,
                handheld=True,
                pin_path=str(tdir / "pin.json"),
                clean_mission=True,
            )
            disp = PygameDisplayAdapter(scale=1)
            ui.handheld.go(Screen.ASSISTANT_INFO)
            ui.handheld.page = 0
            ui.render(disp)
            cmds = [t[-1] for t in ui.handheld.targets]
            self.assertIn(("quick_q", "Why is Mars red? Answer in one sentence."), cmds)
            self.assertIn(("quick_q", "What does EVA stand for?"), cmds)
            self.assertIn(("quick_q", "What is the Moon's surface gravity?"), cmds)
