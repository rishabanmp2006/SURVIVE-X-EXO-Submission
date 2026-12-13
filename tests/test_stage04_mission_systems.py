import tempfile
import unittest
from pathlib import Path

from exo_geodesy import LUNAR_MEAN_RADIUS_M
from exo_mission import MissionManager
from exo_systems import LANDMARK_DB, MissionSystems, estimate, landmarks, point, resource_reading
import math
import sqlite3
import subprocess
import sys
import time
from unittest.mock import patch


class MissionSystemTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "systems.sqlite"
        self.store = MissionSystems(self.path)
        self.mission = MissionManager(state_path=Path(folder.name) / "progress.json").package

    def test_lunar_navigation(self):
        with sqlite3.connect(LANDMARK_DB.as_uri() + "?mode=ro", uri=True) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertGreater(db.execute("SELECT count(*) FROM lunar_features").fetchone()[0], 9000)
        shackleton = landmarks("Shackleton")[0]
        self.assertAlmostEqual(shackleton["lat"], -89.67, delta=1)
        self.assertAlmostEqual(estimate(point("A", 0, 0), point("B", 0, 90))["distance_m"], math.pi * LUNAR_MEAN_RADIUS_M / 2)
        self.assertEqual(estimate(point("A", 0, 179), point("B", 0, -179))["bearing_deg"], 90)
        with self.assertRaises(ValueError):
            self.store.update_nav("LUNA-01", "position", dict(name="Bad", lat=91, lon=0, source="Manual"))
        data = dict(name="Crew", lat=-89.44, lon=124.25, source="Simulated")
        self.store.update_nav("LUNA-01", "position", data)
        self.store.update_nav("LUNA-01", "target", shackleton)
        self.store.update_nav("LUNA-01", "waypoint", shackleton)
        state = MissionSystems(self.path).nav(self.mission)
        self.assertEqual(state["position"]["source"], "Simulated")
        self.assertEqual(len(state["waypoints"]), 3)
        self.assertGreater(state["return"]["distance_m"], 0)

    def test_resources_conversion_unknown_stale_and_invalid(self):
        self.store.record("LUNA-01", "water", resource_reading("water", 500, 1000, 250, "mL", "Manual"))
        self.assertIsNone(self.store.resources("LUNA-01")["hours"])
        self.store.record("LUNA-01", "oxygen", resource_reading("oxygen", 50, 100, 10, "L", "Simulated"))
        self.store.record("LUNA-01", "power", resource_reading("power", 5, 100, 1, "Wh", "Manual"))
        state = MissionSystems(self.path).resources("LUNA-01", history=5)
        self.assertEqual((state["hours"], state["limiting"]), (2, "water"))
        self.assertEqual(state["readings"]["power"]["status"], "Critical")
        self.assertEqual(state["readings"]["water"]["history"][0]["quantity"], .5)
        with self.assertRaises(ValueError):
            resource_reading("water", float("nan"), 4, 1, "L", "Manual")
        with patch("exo_systems.time.time", return_value=time.time() + 1801):
            state = self.store.resources("LUNA-01")
            self.assertEqual(state["readings"]["water"]["status"], "Stale")
            self.assertIsNone(state["hours"])

    def test_ack_requires_receiver_and_survives_restart(self):
        message_id = "a" * 32
        self.store.send(message_id, "crew-1", "crew", "control", "Queued")
        resumed = MissionSystems(self.path)
        resumed.send(message_id, "crew-1", "crew", "control", "Queued")
        self.assertIsNone(resumed.messages("control-1", "control")[0]["acknowledged"])
        with self.assertRaises(ValueError):
            resumed.acknowledge(message_id, "crew-1", "crew")
        resumed.acknowledge(message_id, "control-1", "control")
        resumed.acknowledge(message_id, "control-1", "control")
        outbox = self.store.messages("crew-1", "crew")
        self.assertEqual(len(outbox), 1)
        self.assertEqual(outbox[0]["acknowledged_by"], "control-1")
        self.assertEqual(len([e for e in self.store.events() if "acknowledgement" in e["detail"]]), 1)

    def test_queued_messages_survive_process_exit_without_cleanup(self):
        snippet = (
            "import os, sys; from exo_systems import MissionSystems; "
            "store=MissionSystems(sys.argv[1]); "
            "store.send('e'*32, 'handheld', 'handheld', 'control', 'Persisted before process exit'); "
            "os._exit(0)"
        )
        subprocess.run([sys.executable, "-c", snippet, str(self.path)], check=True, timeout=10)
        resumed = MissionSystems(self.path)
        message = resumed.messages("control-client", "control")[0]
        self.assertEqual(message["body"], "Persisted before process exit")
        self.assertIsNone(message["acknowledged"])

    def test_incident_and_log_bounds(self):
        proc = self.mission["contingency_procedures"][0]
        self.store.set_incident(self.mission, proc["contingency_id"])
        resumed = MissionSystems(self.path)
        self.assertEqual(resumed.get("incident")["procedure"]["steps"], proc["steps"])
        self.assertEqual(resumed.messages("control-1", "control")[0]["priority"], "Emergency")
        resumed.set_incident(self.mission, close=True)
        with self.assertRaises(ValueError):
            resumed.set_incident(self.mission, "missing")
        resumed.set_incident(self.mission)
        self.assertIsNone(resumed.get("incident")["procedure"])
        for _ in range(2000):
            resumed.event("Test", "Bounded")
        self.assertEqual(len(resumed.events(limit=2005)), 2000)
