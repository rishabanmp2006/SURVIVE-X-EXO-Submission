"""Stage 02 LUNAR INTERFACE tests: Lunar Amber theme, Earthrise wallpaper, Splash, PIN, Carousel, Quick Settings."""

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import app
import exo_auth
import neon_wallpaper
import theme
from wokwi.display_adapter import IncrementalEncoder, MAX_CHUNKS, TFTDisplay


class FakeClock:
    def __init__(self, start=100.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class Stage02LunarInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.wp = self.root / "waypoints.json"
        self.pin_file = self.root / "exo_pin.json"
        self.ui = app.SURVIVEXApp(
            storage_path=str(self.wp),
            handheld=True,
            boot_sequence=True,
            pin_path=self.pin_file,
        )
        self.addCleanup(self.ui.close)
        self.h = self.ui.handheld
        self.d = app.HeadlessDisplayAdapter()
        self.now = 100.0

    def render(self):
        self.ui.render(self.d)

    def tap(self, cmd):
        self.render()
        target = next((t for t in self.h.targets if t[-1] == cmd), None)
        self.assertIsNotNone(target, f"Missing target '{cmd}' in {[t[-1] for t in self.h.targets]}")
        x, y, w, h, _ = target
        cx, cy = x + w // 2, y + h // 2
        self.now += 0.5
        self.h.contact("down", cx, cy, self.now)
        self.h.contact("up", cx, cy, self.now + 0.05)
        self.render()

    def test_lunar_amber_palette_and_earthrise_wallpaper(self):
        self.assertEqual(theme.BG, (8, 9, 13))
        self.assertEqual(theme.PANEL, (37, 33, 28))
        self.assertEqual(theme.PRIMARY_AMBER, (255, 181, 71))
        self.assertEqual(theme.GOLD, (255, 216, 138))
        self.assertEqual(theme.TEXT_WHITE, (245, 242, 234))
        self.assertEqual(theme.MUTED, (166, 156, 140))
        self.assertEqual(theme.GREEN, (66, 211, 146))
        self.assertEqual(theme.AMBER, (245, 139, 54))
        self.assertEqual(theme.RED, (255, 69, 69))

        raw = neon_wallpaper.get_rgb_bytes()
        self.assertEqual(len(raw), 320 * 240 * 3)
        # Upper-left space is dark (#08090D region), Earthrise around (224,62) has blue channel > red
        idx_space = (10 * 320 + 10) * 3
        self.assertLess(max(raw[idx_space], raw[idx_space + 1], raw[idx_space + 2]), 30)
        idx_earth = (62 * 320 + 216) * 3
        self.assertGreater(raw[idx_earth + 2], raw[idx_earth])

    def test_pin_manager_salted_hash_and_throttling(self):
        clk = FakeClock(1000.0)
        pm = exo_auth.PinManager(self.root / "pin_test.json", clock=clk)
        self.assertTrue(pm.enabled)
        self.assertTrue(pm.is_default_pin)
        raw_disk = json.loads((self.root / "pin_test.json").read_text())
        self.assertNotIn("1234", raw_disk["pin_hash"])
        self.assertEqual(len(raw_disk["salt_hex"]), 32)

        ok, _ = pm.verify_pin("1234")
        self.assertTrue(ok)

        # 3 wrong attempts trigger 10s throttle
        for _ in range(3):
            ok, msg = pm.verify_pin("9999")
            self.assertFalse(ok)
        self.assertIn("10s", msg)
        ok_early, msg_early = pm.verify_pin("1234")
        self.assertFalse(ok_early)
        self.assertIn("Wait", msg_early)

        clk.advance(10.5)
        ok_after, _ = pm.verify_pin("1234")
        self.assertTrue(ok_after)

        # Change PIN & disable/enable
        ok_set, _ = pm.set_pin("4321")
        self.assertTrue(ok_set)
        self.assertFalse(pm.is_default_pin)
        self.assertFalse(pm.verify_pin("1234")[0])
        self.assertTrue(pm.verify_pin("4321")[0])

        pm.set_enabled(False)
        self.assertFalse(pm.enabled)
        self.assertTrue(pm.verify_pin("0000")[0])

    def test_cold_boot_splash_to_pin_lock_to_carousel(self):
        # Cold boot starts on animated STARTUP splash
        self.assertEqual(self.ui.current_screen, app.Screen.STARTUP)
        tft = TFTDisplay(handheld=True)
        self.ui.render(tft)
        texts = [op[5] for op in tft.ops if op[0] == "t"]
        self.assertTrue(any("SURVIVE-X:" in t for t in texts))
        self.assertTrue(any("INTELLIGENCE. BEYOND EARTH." in t for t in texts))
        self.assertTrue(any("TEAM SYMBIOTE" in t for t in texts))

        # Enter EXO transitions to PIN_LOCK (because PIN is enabled)
        self.tap("enter_exo")
        self.assertEqual(self.ui.current_screen, app.Screen.PIN_LOCK)

        # BACK does not bypass PIN lock
        self.ui.handle_action(app.Action.BACK)
        self.assertEqual(self.ui.current_screen, app.Screen.PIN_LOCK)

        # Wrong PIN via touch keypad stays locked
        for d in "9999":
            self.tap(("pin_digit", d))
        self.assertEqual(self.ui.current_screen, app.Screen.PIN_LOCK)
        self.assertIn("Incorrect", self.h.pin_error)

        # Correct default PIN 1234 unlocks to HOME carousel
        for d in "1234":
            self.tap(("pin_digit", d))
        self.assertEqual(self.ui.current_screen, app.Screen.HOME)

    def test_carousel_navigation_and_all_six_applications(self):
        self.h.go(app.Screen.HOME)
        self.render()
        self.assertEqual(self.h.carousel_idx, 0)

        # Joystick RIGHT advances carousel; LEFT goes back; DOWN moves focus off carousel
        self.ui.handle_action(app.Action.RIGHT)
        self.assertEqual(self.h.carousel_idx, 1)
        self.ui.handle_action(app.Action.RIGHT)
        self.assertEqual(self.h.carousel_idx, 2)
        self.ui.handle_action(app.Action.LEFT)
        self.assertEqual(self.h.carousel_idx, 1)
        self.ui.handle_action(app.Action.LEFT)
        self.assertEqual(self.h.carousel_idx, 0)

        # Touch swipe slides carousel
        self.now += 1.0
        self.h.contact("down", 220, 140, self.now)
        self.h.contact("move", 120, 140, self.now + 0.05)
        self.h.contact("up", 120, 140, self.now + 0.1)
        self.assertEqual(self.h.carousel_idx, 1)

        # Verify all 5 primary category entry points open their screens/overlays
        expected = [
            (0, "contingency", app.Screen.CONTINGENCY),
            (1, "mission_ai", app.Screen.MISSION_AI),
            (2, "lunar_nav", app.Screen.LUNAR_NAV),
            (3, "echo", app.Screen.ECHO_LINK),
        ]
        for idx, cmd, scr in expected:
            self.h.go(app.Screen.HOME)
            self.h.carousel_idx = idx
            self.render()
            self.tap(cmd)
            self.assertEqual(self.ui.current_screen, scr)
            tft = TFTDisplay(handheld=True)
            self.ui.render(tft)
            self.assertLessEqual(len(tft.ops), MAX_CHUNKS)
        self.h.go(app.Screen.HOME)
        self.h.carousel_idx = 4
        self.render()
        self.tap("exploration")
        self.assertEqual(self.h.overlay, "exploration")
        self.tap("atlas")
        self.assertEqual(self.ui.current_screen, app.Screen.ATLAS)

    def test_quick_settings_contingency_and_pin_management(self):
        self.h.go(app.Screen.HOME)
        self.tap("quick_settings")
        self.assertEqual(self.h.overlay, "settings")
        self.render()
        cmds = [t[-1] for t in self.h.targets]
        self.assertIn("contingency", cmds)
        self.assertIn("lock_device", cmds)

        # Open Contingency Mode via Quick Settings
        self.tap("contingency")
        self.assertEqual(self.ui.current_screen, app.Screen.CONTINGENCY)
        self.assertIsNone(self.h.overlay)

        # Manual lock from Quick Settings returns to PIN_LOCK
        self.h.go(app.Screen.HOME)
        self.tap("quick_settings")
        self.tap("lock_device")
        self.assertEqual(self.ui.current_screen, app.Screen.PIN_LOCK)

        # Unlock with 1234, go to System -> PIN/Lock -> Change PIN -> 5678
        for d in "1234":
            self.ui.handle_action(app.Action.CHAR_INPUT, d)
        self.assertEqual(self.ui.current_screen, app.Screen.HOME)
        self.h.carousel_idx = 1
        self.tap("mission_ai")
        self.tap("ai")
        self.h.go(app.Screen.STATUS)
        self.tap(("system_group",9))
        self.tap("settings_more")
        self.tap("pin_settings")
        self.assertEqual(self.h.page, 6)
        self.tap("pin_change_start")
        for d in "5678":
            self.ui.handle_action(app.Action.CHAR_INPUT, d)
        self.assertEqual(self.h.pin_edit_stage, 2)
        for d in "5678":
            self.ui.handle_action(app.Action.CHAR_INPUT, d)
        self.assertEqual(self.h.pin_edit_stage, 0)
        self.assertTrue(self.ui.pin_mgr.verify_pin("5678")[0])

        # Re-lock and verify new PIN works
        self.tap("lock_device")
        self.assertEqual(self.ui.current_screen, app.Screen.PIN_LOCK)
        for d in "5678":
            self.tap(("pin_digit", d))
        self.assertEqual(self.ui.current_screen, app.Screen.HOME)

        # Incremental Profile 3 encoder still works cleanly on Carousel
        enc = IncrementalEncoder("exo2")
        f1 = enc.frame(self.ui, now=10)
        self.assertEqual(json.loads(f1[0])["body"]["mode"], "FULL")
        enc.acknowledge(1)
        self.h.shift_carousel(1)
        f2 = enc.frame(self.ui, now=20)
        self.assertEqual(json.loads(f2[0])["body"]["mode"], "DELTA")


if __name__ == "__main__":
    unittest.main()
