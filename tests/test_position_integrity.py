"""Focused regression tests for the shared Position Integrity Engine and Radar/Nav/Phone integration."""
from pathlib import Path
import tempfile
import time
import unittest

import navigation as nav
from app import SURVIVEXApp
from exo_position import PositionIntegrityEngine, PositionState
from hardware_sensors import LiveSensors
from phone_bridge import PhoneBridge


class PositionIntegrityTests(unittest.TestCase):
    def test_valid_movement_jitter_and_10deg_jump_rejection_and_recovery(self):
        eng = PositionIntegrityEngine(max_staleness_sec=10.0)
        t0 = 1_700_000_000.0

        # 1. Initial valid fix
        r1 = eng.evaluate(
            nav.GPSReading(12.971600, 77.594600, timestamp=t0, accuracy_m=4.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 0.5,
        )
        self.assertEqual(r1.state, PositionState.VALID)
        self.assertTrue(r1.guidance_allowed)
        self.assertEqual(r1.body, "Earth")

        # 2. Normal walking movement (~3 m in 2 s) + stationary jitter (~6 m)
        r2 = eng.evaluate(
            nav.GPSReading(12.971627, 77.594600, timestamp=t0 + 2.0, accuracy_m=4.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 2.2,
        )
        self.assertEqual(r2.state, PositionState.VALID)
        self.assertTrue(r2.guidance_allowed)

        # 3. Physically impossible 10-degree leap over 1 s -> REJECTED & quarantined
        r3 = eng.evaluate(
            nav.GPSReading(22.971627, 87.594600, timestamp=t0 + 3.0, accuracy_m=4.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 3.1,
        )
        self.assertEqual(r3.state, PositionState.REJECTED)
        self.assertFalse(r3.guidance_allowed)
        self.assertIsNone(r3.current_position)
        self.assertAlmostEqual(r3.last_reliable["lat"], 12.971627, places=5)
        self.assertEqual(r3.rejection_count, 1)

        # 4. Subsequent consistent fix back near true location recovers immediately
        r4 = eng.evaluate(
            nav.GPSReading(12.971635, 77.594605, timestamp=t0 + 4.0, accuracy_m=4.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 4.1,
        )
        self.assertEqual(r4.state, PositionState.VALID)
        self.assertTrue(r4.guidance_allowed)

        # 5. Two-fix relocation confirmation after outlier/relocation
        r5 = eng.evaluate(
            nav.GPSReading(13.100000, 77.700000, timestamp=t0 + 5.0, accuracy_m=5.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 5.1,
        )
        self.assertEqual(r5.state, PositionState.REJECTED)
        r6 = eng.evaluate(
            nav.GPSReading(13.100020, 77.700010, timestamp=t0 + 7.0, accuracy_m=5.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 7.1,
        )
        self.assertEqual(r6.state, PositionState.VALID)
        self.assertAlmostEqual(r6.current_position["lat"], 13.100020, places=5)

    def test_duplicate_out_of_order_stale_loss_degraded_and_mode_switch(self):
        eng = PositionIntegrityEngine(max_staleness_sec=10.0)
        t0 = 1_700_000_000.0
        eng.evaluate(
            nav.GPSReading(12.9716, 77.5946, timestamp=t0 + 10.0, accuracy_m=3.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 10.2,
        )

        # Out-of-order timestamp
        ooo = eng.evaluate(
            nav.GPSReading(12.9717, 77.5947, timestamp=t0 + 8.0, accuracy_m=3.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 10.5,
        )
        self.assertEqual(ooo.state, PositionState.REJECTED)
        self.assertFalse(ooo.guidance_allowed)

        # Duplicate timestamp with shifted coordinates
        dup = eng.evaluate(
            nav.GPSReading(12.9800, 77.6000, timestamp=t0 + 10.0, accuracy_m=3.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 10.6,
        )
        self.assertEqual(dup.state, PositionState.REJECTED)

        # Degraded accuracy (22m > 15m degraded threshold, <= 30m max)
        deg = eng.evaluate(
            nav.GPSReading(12.97161, 77.59461, timestamp=t0 + 12.0, accuracy_m=22.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 12.1,
        )
        self.assertEqual(deg.state, PositionState.DEGRADED)
        self.assertTrue(deg.guidance_allowed)

        # Stale timeout (> 10s)
        stale = eng.evaluate(
            nav.GPSReading(12.97161, 77.59461, timestamp=t0 + 12.0, accuracy_m=5.0, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 25.0,
        )
        self.assertEqual(stale.state, PositionState.STALE)
        self.assertFalse(stale.guidance_allowed)
        self.assertIsNone(stale.current_position)
        self.assertIsNotNone(stale.last_reliable)

        # Signal loss
        lost = eng.evaluate(
            nav.GPSReading(0.0, 0.0, timestamp=t0 + 26.0, has_fix=False, sensor_mode=nav.SensorMode.LIVE_GNSS),
            current_time=t0 + 26.0,
        )
        self.assertIn(lost.state, (PositionState.STALE, PositionState.UNAVAILABLE))
        self.assertFalse(lost.guidance_allowed)

        # Provider switch resets continuity cleanly
        sim = eng.evaluate(
            nav.GPSReading(46.7865, -121.7350, timestamp=t0 + 27.0, accuracy_m=3.2, sensor_mode=nav.SensorMode.SIMULATED),
            current_time=t0 + 27.1,
        )
        self.assertEqual(sim.state, PositionState.VALID)
        self.assertTrue(sim.is_simulated)

    def test_radar_and_navigation_suppress_guidance_on_10deg_jump_and_stale(self):
        with tempfile.TemporaryDirectory() as folder:
            now = [1_700_000_000.0]
            sensors = LiveSensors(clock=lambda: now[0], monotonic=lambda: now[0] - 1_700_000_000.0)
            ui = SURVIVEXApp(
                storage_path=str(Path(folder) / "wp.json"),
                live_sensors=sensors,
                live_start=True,
                live_declination=-1.1,
                handheld=True,
            )
            try:
                sensors._gps = nav.GPSReading(
                    12.9716, 77.5946, timestamp=now[0], has_fix=True, accuracy_m=4.0,
                    sensor_mode=nav.SensorMode.LIVE_GNSS, provenance="TEST_GNSS",
                )
                ui.systems.update_nav(ui.mission_mgr.package["mission_id"], "base", {
                    "name": "Base", "lat": 12.9750, "lon": 77.5980, "body": "Earth", "source": "Manual", "category": "Base",
                })
                ui.systems.update_nav(ui.mission_mgr.package["mission_id"], "target", {
                    "name": "Target", "lat": 12.9730, "lon": 77.5960, "body": "Earth", "source": "Manual", "category": "Waypoint",
                })

                with unittest.mock.patch("exo_position.time.time", side_effect=lambda: now[0]):
                    s_ok = ui.radar.snapshot()
                    self.assertTrue(s_ok["guidance_allowed"])
                    self.assertIsNotNone(s_ok["guidance"])
                    self.assertIsNotNone(s_ok["return"])

                    # Inject impossible 10-degree leap 1s later
                    now[0] += 1.0
                    sensors._gps = nav.GPSReading(
                        22.9716, 87.5946, timestamp=now[0], has_fix=True, accuracy_m=4.0,
                        sensor_mode=nav.SensorMode.LIVE_GNSS, provenance="TEST_GNSS",
                    )
                    nav_st = ui.navigation_state()
                    self.assertFalse(nav_st.has_position)
                    rad_st = ui.radar.snapshot()
                    self.assertFalse(rad_st["guidance_allowed"])
                    self.assertEqual(rad_st["validity"], "rejected")
                    self.assertIsNone(rad_st["guidance"])
                    self.assertIsNone(rad_st["return"])
                    # Historical point retained with Earth tag, NOT jumped coordinate
                    self.assertAlmostEqual(rad_st["position"]["lat"], 12.9716, places=4)
            finally:
                ui.close()

    def test_phone_bridge_diagnostics_filters_coordinates_and_validates_provider(self):
        with tempfile.TemporaryDirectory() as folder:
            pb = PhoneBridge("192.168.1.10/24", Path(folder) / "c.pem", Path(folder) / "k.pem")
            sess = pb.receive("/start", {})["session"]
            now = time.time()
            pb.receive("/sample", {
                "session": sess, "seq": 1, "sent": now,
                "position": {"lat": 12.9716, "lon": 77.5946, "accuracy": 6.5, "time": now, "provider": "fused"},
            })
            diag = pb.diagnostics()
            self.assertTrue(diag["connected"])
            self.assertEqual(diag["provider"], "fused")
            self.assertEqual(diag["state"], "VALID")
            self.assertEqual(diag["accuracy_m"], 6.5)
            self.assertNotIn("lat", diag)
            self.assertNotIn("lon", diag)


if __name__ == "__main__":
    unittest.main()
