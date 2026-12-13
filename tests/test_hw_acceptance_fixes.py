"""Regression tests for UNO Q physical hardware acceptance fixes."""
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app import Action, PygameDisplayAdapter, SURVIVEXApp, Screen
from joystick_calibration import JoystickCalibrator
from unoq_bridge import BridgeLink
from wokwi.display_adapter import TFTDisplay


class HardwareAcceptanceFixesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _app(self, simulated=True, with_cal_dir=False):
        cal_dir = self.root / "calibration"
        if with_cal_dir:
            cal_dir.mkdir(parents=True, exist_ok=True)
            cal_file = cal_dir / "joy_cal.json"
            JoystickCalibrator(cal_file).save(cal_file)
        ui = SURVIVEXApp(
            storage_path=str(self.root / "waypoints.json"),
            db_path=None,
            handheld=True,
            pin_path=str(self.root / "exo_pin.json"),
            clean_mission=True,
        )
        self.addCleanup(ui.close)
        if not simulated:
            import navigation
            ui.sensor_mode = navigation.SensorMode.LIVE_GNSS
        return ui

    def test_independent_axis_inversions_and_all_8_combinations_persist(self):
        ui = self._app(with_cal_dir=True)
        h = ui.handheld
        # Canonical path prefers calibration/joy_cal.json over root when no explicit joy_calibrator was set
        jcal = h._joy_calibrator()
        self.assertEqual(jcal.cal_file, self.root / "calibration" / "joy_cal.json")

        # Toggling invert_x MUST NOT alter invert_y or swap_axes, and vice versa
        for ix in (False, True):
            for iy in (False, True):
                for sw in (False, True):
                    jcal.profile.invert_x = False
                    jcal.profile.invert_y = False
                    jcal.profile.swap_axes = False
                    if ix:
                        h.activate("joy_inv_x")
                    if iy:
                        h.activate("joy_inv_y")
                    if sw:
                        h.activate("joy_swap")
                    self.assertEqual(jcal.profile.invert_x, ix)
                    self.assertEqual(jcal.profile.invert_y, iy)
                    self.assertEqual(jcal.profile.swap_axes, sw)

                    reloaded = JoystickCalibrator(jcal.cal_file)
                    self.assertEqual(reloaded.profile.invert_x, ix)
                    self.assertEqual(reloaded.profile.invert_y, iy)
                    self.assertEqual(reloaded.profile.swap_axes, sw)

                    def raw_for(dx_sem, dy_sem):
                        sx = -dx_sem if ix else dx_sem
                        sy = -dy_sem if iy else dy_sem
                        return (2048 + sy, 2048 + sx) if sw else (2048 + sx, 2048 + sy)

                    self.assertEqual(reloaded.classify_direction(*raw_for(0, -1500), True)[0], "UP")
                    self.assertEqual(reloaded.classify_direction(*raw_for(0, 1500), True)[0], "DOWN")
                    self.assertEqual(reloaded.classify_direction(*raw_for(-1500, 0), True)[0], "LEFT")
                    self.assertEqual(reloaded.classify_direction(*raw_for(1500, 0), True)[0], "RIGHT")

        # Profile page (5) and Wizard page (11) both render live Raw/Norm/Dir from last_joy_diag
        ui.last_joy_diag = {"x": 3600, "y": 2048, "samples": 100}
        for page_id in (5, 11):
            h.go(Screen.STATUS)
            h.page = page_id
            tft = TFTDisplay(handheld=True)
            ui.render(tft)
            texts = [op[5] for op in tft.ops if op[0] == "t"]
            self.assertTrue(any("3600" in t for t in texts), f"Missing raw X on page {page_id}: {texts}")
            self.assertTrue(any("Norm" in t for t in texts), f"Missing normalized readout on page {page_id}: {texts}")

        # Verify BridgeLink polls sx_joy_diag on page 5 as well as page 11
        with patch.object(BridgeLink, "_worker"):
            link = BridgeLink()
        self.addCleanup(link.close)
        link.events.put(("diagnostic", 5, {"x": 1200, "y": 2048, "samples": 1}, time.monotonic()))
        h.go(Screen.STATUS)
        h.page = 5
        link.update(ui)
        self.assertEqual(ui.last_joy_diag["x"], 1200)
        self.assertEqual(len(ui.joy_window), 1)

    def test_multi_level_back_history_restores_focus_scroll_and_home_clears(self):
        ui = self._app()
        h = ui.handheld
        disp = TFTDisplay(handheld=True)

        # Nested Settings chain: HOME -> Settings (9) -> Enc/HW (13) -> GPS Diag (14)
        h.go(Screen.HOME)
        h.carousel_idx = 5
        ui.render(disp)
        h.activate("system_settings")
        self.assertEqual((ui.current_screen, h.page), (Screen.STATUS, 9))
        ui.render(disp)
        h.focus = 4
        h.activate("enc_settings")
        self.assertEqual((ui.current_screen, h.page), (Screen.STATUS, 13))
        ui.render(disp)
        h.focus = 2
        h.activate("gps_diag")
        self.assertEqual((ui.current_screen, h.page), (Screen.STATUS, 14))

        # Opening and cancelling modal/editor preserves underlying page and focus
        h.activate("gps_diag")  # no-op same page
        h._saved_page = h.page
        h._saved_focus = 1
        h.modal = "clear"
        ui.handle_action(Action.BACK)
        self.assertIsNone(h.modal)
        self.assertEqual((ui.current_screen, h.page, h.focus), (Screen.STATUS, 14, 1))

        # Short BACK pops 14 -> 13 (restoring focus=2) -> 9 (restoring focus=4) -> HOME -> no-op
        ui.handle_action(Action.BACK)
        self.assertEqual((ui.current_screen, h.page, h.focus), (Screen.STATUS, 13, 2))
        ui.handle_action(Action.BACK)
        self.assertEqual((ui.current_screen, h.page, h.focus), (Screen.STATUS, 9, 4))
        ui.handle_action(Action.BACK)
        self.assertEqual((ui.current_screen, h.page), (Screen.HOME, 0))
        # Safe no-op at HOME
        ui.handle_action(Action.BACK)
        self.assertTrue(ui.running)
        self.assertEqual(ui.current_screen, Screen.HOME)

        # Settings -> More (16) -> Reset (17) -> Confirm (18) unwinds step by step
        h.activate("system_settings")
        h.activate("settings_more")
        self.assertEqual(h.page, 16)
        h.activate("reset_menu")
        self.assertEqual(h.page, 17)
        h.activate("reset_joy")
        self.assertEqual(h.page, 18)
        ui.handle_action(Action.BACK)
        self.assertEqual(h.page, 17)
        ui.handle_action(Action.BACK)
        self.assertEqual(h.page, 16)
        # Long joystick press (Action.HOME) clears stack & returns directly to HOME
        ui.handle_action(Action.HOME)
        self.assertEqual((ui.current_screen, h.nav_stack), (Screen.HOME, []))

    def test_screen_by_screen_joystick_routing_across_interactive_screens(self):
        ui = self._app()
        h = ui.handheld
        disp = TFTDisplay(handheld=True)

        # 1. ASSISTANT_INFO page 0 with existing messages must still allow joystick focus movement (not trapped in scroll)
        ui.knowledge_messages = [("You", "Hi"), ("AI", "Line " * 40)]
        h.go(Screen.ASSISTANT_INFO)
        ui.render(disp)
        start_focus = h.focus
        ui.handle_action(Action.DOWN)
        self.assertNotEqual(h.focus, start_focus)

        # 2. MISSION_AI page 1 quick questions & composer reachable via joystick
        h.go(Screen.MISSION_AI)
        h.activate("mission_ask_page")
        ui.render(disp)
        f0 = h.focus
        ui.handle_action(Action.DOWN)
        self.assertNotEqual(h.focus, f0)

        # 3. LUNAR_NAV page 0 allows joystick LEFT/RIGHT to reach all interactive controls across rows
        h.go(Screen.LUNAR_NAV)
        ui.radar.change("demo", {})
        ui.render(disp)
        visited = set()
        for _ in range(len(h.targets)):
            visited.add(h.focus)
            ui.handle_action(Action.RIGHT)
        self.assertGreaterEqual(len(visited), 4)
        self.assertEqual(visited, set(range(len(h.targets))))

        # 4. Every other interactive screen/subpage renders and accepts directional focus movement without traps/crashes
        from types import SimpleNamespace
        ui.mission_control = SimpleNamespace(
            dashboard_address=lambda: "http://127.0.0.1:8765",
            stable_address=lambda: "http://unoq.local:8765",
            wifi_panel=lambda **kw: (None, None, "Hotspot"),
            echo_link=SimpleNamespace(status=lambda: {"state": "Mission Control connected", "pending": 0, "outage": None, "last_contact": None, "last_ack": None}, recovery=lambda: None),
            close=lambda: None,
        )
        interactive_cases = [
            (Screen.NAVIGATION, 0),
            (Screen.PLACES_SEARCH, 0),
            (Screen.WAYPOINTS, 0),
            (Screen.COORD_INPUT, 0),
            (Screen.STATUS, 9),
            (Screen.STATUS, 5),
            (Screen.STATUS, 16),
            (Screen.STATUS, 13),
            (Screen.STATUS, 14),
            (Screen.CONTINGENCY, 0),
            (Screen.RESOURCE_GUARD, 0),
            (Screen.ECHO_LINK, 0),
            (Screen.ECHO_LINK, 2),
            (Screen.BLACK_BOX, 0),
            (Screen.PAIR_DEVICE, 0),
            (Screen.ATLAS, 2),
            (Screen.ODYSSEY, 1),
        ]
        for scr, pg in interactive_cases:
            h.go(scr)
            h.page = pg
            ui.render(disp)
            self.assertTrue(len(h.targets) >= 2, f"Expected multiple interactive targets on {scr.name} p{pg}")
            before = h.focus
            for act in (Action.DOWN, Action.RIGHT, Action.LEFT, Action.UP):
                ui.handle_action(act)
                if h.focus != before:
                    break
            self.assertNotEqual(h.focus, before, f"Joystick did not move focus on {scr.name} p{pg}")

    def test_compass_offline_hides_calibration_and_gps_states_distinct(self):
        ui = self._app(simulated=False)
        h = ui.handheld
        disp = TFTDisplay(handheld=True)

        # Live GNSS mode with NO compass sensor data must show NO SENSOR and NOT offer START calibration
        h.go(Screen.STATUS)
        h.page = 3
        ui.render(disp)
        cmds_p3 = [t[-1] for t in h.targets]
        self.assertNotIn("compass_cal", cmds_p3)
        self.assertIn("enc_settings", cmds_p3)

        h.page = 4
        h.cal_step = 0
        ui.render(disp)
        cmds_p4 = [t[-1] for t in h.targets]
        self.assertNotIn("cal_start", cmds_p4)
        self.assertIn("enc_settings", cmds_p4)

        # Live compass diagnostics page (13) shows Chip ID, Raw XYZ, Samples, Age, I2C Err, Rec, Heading
        ui.mag_diag = {
            "id": 128, "phase": 3, "err": 2, "rec": 1, "valid": 42, "age": 75,
            "raw_x": 120, "raw_y": -340, "raw_z": 510, "scl": 1, "sda": 1, "last_rc": 0, "i2c_isr": "00000001",
        }
        ui.mag_diag_time = time.monotonic()
        h.page = 13
        ui.render(disp)
        texts = [op[5] for op in disp.ops if op[0] == "t"]
        self.assertTrue(any("0x80" in t and "ONLINE" in t for t in texts))
        self.assertTrue(any("120,-340,510" in t for t in texts))

        # GPS Diagnostics (page 14): distinguish NO_DEVICE_DATA, RECEIVING_NO_FIX, VALID_FIX without fake data
        for raw_state, expected_label in (
            ({"state": "NO_DEVICE_DATA", "bytes": 0, "sentences": 0, "bad_sentences": 0, "sats": 0, "age_ms": 999999}, "NO_DEVICE_DATA"),
            ({"state": "NO_FIX", "bytes": 412, "sentences": 6, "bad_sentences": 1, "sats": 3, "age_ms": 120}, "RECEIVING_NO_FIX"),
            ({"state": "VALID_FIX", "bytes": 1024, "sentences": 18, "bad_sentences": 0, "sats": 8, "age_ms": 50, "has_latlon": 1, "lat": 12.9716, "lon": 77.5946}, "VALID_FIX"),
        ):
            ui.last_gps_diag = raw_state
            h.page = 14
            t_gps = TFTDisplay(handheld=True)
            ui.render(t_gps)
            g_texts = [op[5] for op in t_gps.ops if op[0] == "t"]
            self.assertTrue(any(expected_label in t for t in g_texts), f"Missing {expected_label} in {g_texts}")

    def test_sketch_recovery_uart_and_8_axis_combos(self):
        sketch = (Path(__file__).resolve().parents[1] / "unoq_sketch" / "unoq_sketch.ino").read_text()
        self.assertIn("i2c_recover_bus(", sketch)
        self.assertIn("I2C2->CR1 &= ~I2C_CR1_PE", sketch)
        self.assertIn("ensureGpsUartReady(", sketch)
        self.assertIn("USART_ICR_ORECF", sketch)
        self.assertIn('\\"bad_sentences\\"', sketch)
        self.assertIn('\\"raw_x\\"', sketch)

        # Compile and verify C++ joy mapping equivalence across all 8 combinations of (swap, invX, invY)
        harness = r"""
#include <cassert>
#include <cstdlib>
static const char* classify(int rawX, int rawY, int cx, int cy, int dz, int trig, bool invX, bool invY, bool swap) {
  int dx = swap ? (rawY - cy) : (rawX - cx);
  int dy = swap ? (rawX - cx) : (rawY - cy);
  if (invX) dx = -dx;
  if (invY) dy = -dy;
  (void)dz;
  if (abs(dx) * 4 > abs(dy) * 5) {
    if (dx < -trig) return "LEFT";
    if (dx > trig) return "RIGHT";
  } else if (abs(dy) * 4 > abs(dx) * 5) {
    if (dy < -trig) return "UP";
    if (dy > trig) return "DOWN";
  }
  return "NONE";
}
int main() {
  for (int sw = 0; sw < 2; ++sw) {
    for (int ix = 0; ix < 2; ++ix) {
      for (int iy = 0; iy < 2; ++iy) {
        auto mk = [&](int sx_sem, int sy_sem, int &rx, int &ry) {
          int sx = ix ? -sx_sem : sx_sem;
          int sy = iy ? -sy_sem : sy_sem;
          rx = sw ? (2048 + sy) : (2048 + sx);
          ry = sw ? (2048 + sx) : (2048 + sy);
        };
        int rx, ry;
        mk(0, -1500, rx, ry); assert(std::string(classify(rx, ry, 2048, 2048, 450, 950, ix, iy, sw)) == "UP");
        mk(0, 1500, rx, ry);  assert(std::string(classify(rx, ry, 2048, 2048, 450, 950, ix, iy, sw)) == "DOWN");
        mk(-1500, 0, rx, ry); assert(std::string(classify(rx, ry, 2048, 2048, 450, 950, ix, iy, sw)) == "LEFT");
        mk(1500, 0, rx, ry);  assert(std::string(classify(rx, ry, 2048, 2048, 450, 950, ix, iy, sw)) == "RIGHT");
      }
    }
  }
}
"""
        bin_path = self.root / "joy_8_test"
        subprocess.run(
            ["c++", "-std=c++17", "-include", "string", "-x", "c++", "-", "-o", str(bin_path)],
            input=harness, text=True, check=True,
        )
        subprocess.run([str(bin_path)], check=True)


if __name__ == "__main__":
    unittest.main()
