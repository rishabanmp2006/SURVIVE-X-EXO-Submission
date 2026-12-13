import tempfile
import time
import unittest
from pathlib import Path

from app import Action, PygameDisplayAdapter, SURVIVEXApp, Screen
from joystick_calibration import JoystickCalibrator


class HardwareControlsAndSettingsTests(unittest.TestCase):
    def test_all_axis_swap_inversion_and_diagonal_suppression(self):
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "joy_cal.json"
            cal = JoystickCalibrator(cal_path)

            # Test all 8 combinations of (swap_axes, invert_x, invert_y)
            for swap in (False, True):
                for inv_x in (False, True):
                    for inv_y in (False, True):
                        center = [(2048, 2048)] * 5
                        def make_raw(dx_sem, dy_sem):
                            sx = -dx_sem if inv_x else dx_sem
                            sy = -dy_sem if inv_y else dy_sem
                            if swap:
                                return (2048 + sy, 2048 + sx)
                            return (2048 + sx, 2048 + sy)

                        up = [make_raw(0, -1500)] * 4
                        down = [make_raw(0, 1500)] * 4
                        left = [make_raw(-1500, 0)] * 4
                        right = [make_raw(1500, 0)] * 4

                        ok, msg = cal.calibrate_from_directional_samples(center, up, down, left, right)
                        self.assertTrue(ok, f"Failed for swap={swap} inv_x={inv_x} inv_y={inv_y}: {msg}")
                        self.assertEqual(cal.profile.swap_axes, swap)
                        self.assertEqual(cal.profile.invert_x, inv_x)
                        self.assertEqual(cal.profile.invert_y, inv_y)

                        self.assertEqual(cal.classify_direction(*up[0], True)[0], "UP")
                        self.assertEqual(cal.classify_direction(*down[0], True)[0], "DOWN")
                        self.assertEqual(cal.classify_direction(*left[0], True)[0], "LEFT")
                        self.assertEqual(cal.classify_direction(*right[0], True)[0], "RIGHT")

                        # Diagonal (equal X/Y deflection) must be suppressed
                        diag = make_raw(1200, -1200)
                        self.assertIsNone(cal.classify_direction(*diag, True)[0])

            # Deadzone & hysteresis check
            cal.restore_defaults()
            self.assertEqual(cal.classify_direction(2200, 2048, True), (None, True))
            ev, armed = cal.classify_direction(3500, 2048, True)
            self.assertEqual(ev, "RIGHT")
            self.assertFalse(armed)
            # Inside trigger but outside deadzone stays disarmed
            ev2, armed2 = cal.classify_direction(2700, 2048, armed)
            self.assertIsNone(ev2)
            self.assertFalse(armed2)
            # Return to deadzone re-arms
            ev3, armed3 = cal.classify_direction(2050, 2048, armed2)
            self.assertIsNone(ev3)
            self.assertTrue(armed3)

    def test_invalid_calibration_preserves_previous_and_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "joy_cal.json"
            cal = JoystickCalibrator(cal_path)
            ok, _ = cal.calibrate_from_directional_samples(
                [(2048, 2048)] * 5,
                [(2048, 500)] * 4,
                [(2048, 3600)] * 4,
                [(500, 2048)] * 4,
                [(3600, 2048)] * 4,
            )
            self.assertTrue(ok)
            cal.profile.encoder_invert = True
            cal.profile.repeat_interval_ms = 150
            cal.save(cal_path)

            # Reject invalid calibration (UP and DOWN same direction)
            bad_ok, _ = cal.calibrate_from_directional_samples(
                [(2048, 2048)] * 5,
                [(2048, 500)] * 4,
                [(2048, 600)] * 4,
                [(500, 2048)] * 4,
                [(3600, 2048)] * 4,
            )
            self.assertFalse(bad_ok)
            # Previous valid calibration preserved on reload
            cal2 = JoystickCalibrator(cal_path)
            self.assertTrue(cal2.profile.encoder_invert)
            self.assertEqual(cal2.profile.repeat_interval_ms, 150)

    def test_home_carousel_semantics_and_settings_pages(self):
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
            ui.handheld.go(Screen.HOME)
            ui.render(disp)

            # Verify SETTINGS is in Home carousel
            titles = [c[0] for c in ui.handheld._carousel_apps(ui)]
            self.assertIn("SETTINGS", titles)

            # UP/DOWN on Home carousel must NOT shift carousel horizontally
            start_idx = ui.handheld.carousel_idx
            ui.handle_action(Action.UP)
            self.assertEqual(ui.handheld.carousel_idx, start_idx)
            ui.handheld.focus = 0
            ui.handle_action(Action.RIGHT)
            self.assertNotEqual(ui.handheld.carousel_idx, start_idx)

            # Open Settings and verify every sub-page renders and Back returns to page 9
            ui.handheld.activate("system_settings")
            self.assertEqual(ui.current_screen, Screen.STATUS)
            self.assertEqual(ui.handheld.page, 9)
            ui.render(disp)

            for cmd, expected_page in (
                ("joy_cal", 5),
                ("joy_wizard", 11),
                ("touch_cal_wiz", 12),
                ("enc_settings", 13),
                ("gps_diag", 14),
                ("settings_more", 16),
            ):
                ui.handheld.activate(cmd)
                self.assertEqual(ui.handheld.page, expected_page)
                ui.render(disp)
                ui.handheld.activate("back")
                self.assertEqual(ui.handheld.page, 9)

            # Encoder invert toggle & GPS no-data display
            ui.handheld.activate("enc_inv_toggle")
            self.assertTrue(ui.joy_calibrator.profile.encoder_invert)
            ui.last_gps_diag = {"state": "NO_DEVICE_DATA", "bytes": 0, "sentences": 0, "sats": 0}
            ui.handheld.activate("gps_diag")
            ui.render(disp)
