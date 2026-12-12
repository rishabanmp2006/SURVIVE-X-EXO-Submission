"""Regression tests for Compass 0..359 deg arrow integrity and restored Earth navigation."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as exo_app
import compass_calibration as cc
import exo_radar_panel as radar_panel
from hardware_sensors import LiveSensors
from navigation import GPSReading, SensorMode
from wokwi.display_adapter import IncrementalEncoder, TFTDisplay, bounds, radar_delta, rgb565


EXPLICIT_ANGLES = (0, 45, 90, 135, 179, 180, 181, 200, 225, 250, 269, 270, 271, 315, 359)


def _select_target(hh, target_cmd):
    disp = TFTDisplay(handheld=True)
    hh.ui.render(disp)
    cmds = [t[-1] for t in hh.targets]
    if target_cmd not in cmds:
        raise AssertionError(f"Command {target_cmd!r} not in targets: {cmds}")
    idx = cmds.index(target_cmd)
    hh.focus = idx
    hh.activate(target_cmd)
    hh.ui.render(disp)
    return disp


class Compass360Tests(unittest.TestCase):
    def test_all_renderers_keep_arrow_visible_across_0_to_359(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            now = time.time()
            sens = LiveSensors(clock=lambda: now)
            sens._gps = GPSReading(12.90, 77.60, accuracy_m=8.0, timestamp=now, sensor_mode=SensorMode.LIVE_GNSS)
            ui = exo_app.SURVIVEXApp(
                storage_path=str(t / "wp.json"),
                db_path=str(ROOT / "places_bengaluru.db"),
                live_sensors=sens,
                handheld=True,
                pin_path=t / "pin.json",
                clean_mission=True,
            )
            ui.sensor_mode = SensorMode.LIVE_GNSS
            ui.unlocked = True
            hh = ui.handheld
            green565 = rgb565(radar_panel.GREEN)

            # 1. Proximity Radar arrow across 0..359 deg (including negative input -45)
            ui.current_screen = exo_app.Screen.LUNAR_NAV
            hh.page = 0
            prev = None
            for deg in list(range(360)) + [-45.0]:
                sens.compass_sample(float(deg % 360.0), True, now)
                disp = TFTDisplay(handheld=True)
                ui.render(disp)
                arrow_lines = [op for op in disp.ops if op[0] == "l" and op[5] == green565]
                self.assertEqual(len(arrow_lines), 4, f"Missing radar arrow lines at {deg}")
                for op in arrow_lines:
                    x0, y0, x1, y1 = bounds(op)
                    self.assertGreaterEqual(x0, 2)
                    self.assertGreaterEqual(y0, 29)
                    self.assertLessEqual(x1, 179)
                    self.assertLessEqual(y1, 201)
                if prev is not None and deg != -45.0:
                    self.assertIsNotNone(radar_delta(prev, disp.ops))
                prev = disp.ops

            # 2. Earth Compass Dial (STATUS page=3) across 0..359 deg
            ui.current_screen = exo_app.Screen.STATUS
            hh.page = 3
            for deg in range(360):
                sens.compass_sample(float(deg), True, now)
                disp = TFTDisplay(handheld=True)
                ui.render(disp)
                needle_lines = [
                    op for op in disp.ops
                    if op[0] == "l" and abs(op[1] - 160) <= 1 and abs(op[2] - 98) <= 1
                ]
                self.assertGreaterEqual(len(needle_lines), 3, f"Missing compass dial needle at {deg}")

            # 3. Navigation local arrow + IncrementalEncoder across all 15 explicit headings
            ui.waypoint_mgr.add_waypoint("Dest", 12.91, 77.61, activate=True)
            ui.current_screen = exo_app.Screen.NAVIGATION
            enc = IncrementalEncoder("compass360")
            enc.local_arrow = True
            ui.live_declination = -1.3
            for deg in EXPLICIT_ANGLES:
                now_c = time.time()
                sens.clock = lambda: now_c
                sens.compass_sample(float(deg), True, now_c)
                disp = TFTDisplay(handheld=True)
                disp.local_arrow = True
                disp.arrow_tick = 1000
                disp.arrow_ttl_ms = 2500
                ui.render(disp)
                a_ops = [op for op in disp.ops if op[0] == "a"]
                self.assertEqual(len(a_ops), 1, f"Missing Navigation arrow at {deg}: state={ui.navigation_state().to_destination(ui.waypoint_mgr.get_active_waypoint())} ops={disp.ops[-8:]}")
                pkts = enc.frame(ui, 1000)
                if pkts is not None:
                    self.assertGreaterEqual(len(pkts), 2)
                    enc.acknowledge(enc.frame_id)

    def test_disturbed_180_270_field_stays_rejected_and_shows_honest_hud(self):
        # Reproduce observed UNO Q hard-iron offset mismatch where WEAK_FIELD triggers near offset=(220, -48)
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            cal = cc.CompassCalibrator(cal_file=t / "cal.json")
            cal.offset_x = 220.0134
            cal.offset_y = -48.2839
            cal.scale_x = 1.025146
            cal.scale_y = 0.97563
            cal.mounting_offset_deg = 137.34
            cal.ref_field_mag = 547.44
            cal.cal_status = "VERIFIED"
            cal.alignment_verified = True
            cal.is_calibrated = True

            res = cal.assess_sample(171.0, 78.0, -199.0)
            self.assertTrue(res["disturbance"])
            self.assertEqual(res["disturbance_reason"], "WEAK_FIELD")

            now = time.time()
            sens = LiveSensors(clock=lambda: now)
            sens._gps = GPSReading(12.90, 77.60, accuracy_m=8.0, timestamp=now, sensor_mode=SensorMode.LIVE_GNSS)
            sens.compass_sample(
                res["heading_deg"],
                True,
                now,
                field_mag=res["field_mag_xy"],
                ref_field_mag=res["ref_field_mag"],
                magnetic_disturbance=True,
                disturbance_reason=res["disturbance_reason"],
            )
            ui = exo_app.SURVIVEXApp(
                storage_path=str(t / "wp.json"),
                db_path=str(ROOT / "places_bengaluru.db"),
                live_sensors=sens,
                handheld=True,
                pin_path=t / "pin.json",
                clean_mission=True,
            )
            ui.sensor_mode = SensorMode.LIVE_GNSS
            ui.unlocked = True
            ui.current_screen = exo_app.Screen.LUNAR_NAV
            snap = ui.radar.snapshot()
            self.assertIsNone(snap["heading"])
            self.assertEqual(snap["compass_state"], "DISTURBED")

            disp = TFTDisplay(handheld=True)
            ui.render(disp)
            joined = "\n".join(str(x) for x in disp.ops)
            self.assertIn("Heading Disturbed", joined)


class EarthNavigationTests(unittest.TestCase):
    def test_earth_vs_space_isolation_and_nearby_categories(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            now = time.time()
            sens = LiveSensors(clock=lambda: now)
            sens._gps = GPSReading(
                12.9121, 77.6446, accuracy_m=9.0, timestamp=now,
                sensor_mode=SensorMode.LIVE_GNSS, provenance="MOBILE_FUSED_FUSED"
            )
            ui = exo_app.SURVIVEXApp(
                storage_path=str(t / "wp.json"),
                db_path=str(ROOT / "places_bengaluru.db"),
                live_sensors=sens,
                handheld=True,
                pin_path=t / "pin.json",
                clean_mission=True,
            )
            ui.sensor_mode = SensorMode.LIVE_GNSS
            ui.unlocked = True
            hh = ui.handheld
            hh.go(exo_app.Screen.LUNAR_NAV)

            # Real OSM categories in places_bengaluru.db
            cats = ui.radar.earth_categories()
            cat_keys = [c[0] for c in cats]
            for expected in (None, "hospital", "clinic", "police", "water_source", "shelter", "settlement"):
                self.assertIn(expected, cat_keys)

            # Nearby Hospitals sorted ascending by geodesic distance
            _select_target(hh, ("exo_page", 5))
            self.assertEqual(hh.page, 5)
            _select_target(hh, ("exo_r_near_cat", "hospital"))
            self.assertEqual(hh.page, 1)
            self.assertGreater(len(hh.exo_results), 0)
            self.assertTrue(all(r["body"] == "Earth" and r["category"] == "hospital" for r in hh.exo_results))
            dists = [r["distance_m"] for r in hh.exo_results]
            self.assertEqual(dists, sorted(dists))

            # Select first hospital -> details -> Set destination -> synced with Turn Arrow screen
            first = hh.exo_results[0]
            _select_target(hh, ("exo_r_result", first))
            self.assertEqual(hh.page, 2)
            _select_target(hh, ("exo_r_target", first))
            self.assertEqual(hh.page, 0)
            self.assertEqual(ui.radar.snapshot()["target"]["name"], first["name"])

            # Verify Menu -> Turn Arrow sees same active Earth destination cleanly
            _select_target(hh, ("exo_page", 4))
            _select_target(hh, "nav")
            self.assertEqual(ui.current_screen, exo_app.Screen.NAVIGATION)
            disp = TFTDisplay(handheld=True)
            ui.render(disp)
            rendered_nav = "\n".join(str(x) for x in disp.ops)
            self.assertIn(first["name"][:12], rendered_nav)
            self.assertNotIn("PHONE_FUSED", rendered_nav)
            self.assertNotIn("MOBILE_FUSED", rendered_nav)

            # Back returns to Earth Nav Menu (LUNAR_NAV page 4), toggle to SPACE isolates from Earth GPS
            ui.handle_action(exo_app.Action.BACK)
            self.assertEqual(ui.current_screen, exo_app.Screen.LUNAR_NAV)
            self.assertEqual(hh.page, 4)
            _select_target(hh, "exo_r_env")
            snap_space = ui.radar.snapshot()
            self.assertEqual(snap_space["env_mode"], "SPACE")
            self.assertIsNone(snap_space["position"])
            self.assertEqual(snap_space["status"], "Lunar position unset")
            self.assertEqual(snap_space["nearby"], [])

            # Search in SPACE mode returns Moon targets only (Shackleton)
            space_items = ui.radar.nearby_space()
            self.assertTrue(space_items and all(i["body"] == "Moon" for i in space_items))

            # Switch back to EARTH -> live Earth GPS restored without affecting waypoints.json
            _select_target(hh, ("exo_page", 4))
            _select_target(hh, "exo_r_env")
            self.assertEqual(ui.radar.snapshot()["env_mode"], "EARTH")
            self.assertTrue(ui.radar.snapshot()["guidance_allowed"])
            self.assertEqual([w.name for w in ui.waypoint_mgr.list_waypoints()], ["Columbia Crest", "Camp Muir", "Paradise Lodge"])

    def test_earth_nav_menu_compass_and_saved_waypoints_back_navigation(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            now = time.time()
            sens = LiveSensors(clock=lambda: now)
            sens._gps = GPSReading(12.8452, 77.6602, accuracy_m=6.0, timestamp=now, sensor_mode=SensorMode.LIVE_GNSS)
            sens.compass_sample(225.0, True, now)
            ui = exo_app.SURVIVEXApp(
                storage_path=str(t / "wp.json"),
                db_path=str(ROOT / "places_bengaluru.db"),
                live_sensors=sens,
                handheld=True,
                pin_path=t / "pin.json",
                clean_mission=True,
            )
            ui.sensor_mode = SensorMode.LIVE_GNSS
            ui.unlocked = True
            hh = ui.handheld
            hh.go(exo_app.Screen.LUNAR_NAV)

            # Menu -> Earth Compass -> Back -> LUNAR_NAV page 4
            _select_target(hh, ("exo_page", 4))
            _select_target(hh, "compass_dial")
            self.assertEqual(ui.current_screen, exo_app.Screen.STATUS)
            self.assertEqual(hh.page, 3)
            ui.handle_action(exo_app.Action.BACK)
            self.assertEqual(ui.current_screen, exo_app.Screen.LUNAR_NAV)
            self.assertEqual(hh.page, 4)

            # Menu -> GPS & Signal -> Back -> LUNAR_NAV page 4
            _select_target(hh, "sensors")
            self.assertEqual(ui.current_screen, exo_app.Screen.STATUS)
            ui.handle_action(exo_app.Action.BACK)
            self.assertEqual(ui.current_screen, exo_app.Screen.LUNAR_NAV)


if __name__ == "__main__":
    unittest.main()
