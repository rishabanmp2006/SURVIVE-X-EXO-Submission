"""Regression tests for ATLAS navigation escape, joystick short/long press MCU
semantics, universal Home shortcut gating, control hints, and SPI3 termination.
"""
import ctypes as c
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from app import Action, Screen, SURVIVEXApp
from exo_render.atlas_stream import AtlasStream
from unoq_bridge import BridgeLink
from wokwi.display_adapter import IncrementalEncoder, TFTDisplay, dispatch_action

ROOT = Path(__file__).resolve().parents[1]

_BTN_CPP = r"""
#include "__HEADER__"

static sx_input::JoyButtonState g_st{};

extern "C" {
void btn_reset() {
  sx_input::resetJoyButton(g_st);
}

int btn_step(int is_low, uint32_t now_ms, int can_emit) {
  return static_cast<int>(sx_input::stepJoyButton(g_st, is_low != 0, now_ms, can_emit != 0));
}
}
"""


class AtlasEscapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        src = Path(cls.tmp.name) / "joy_btn.cpp"
        so = Path(cls.tmp.name) / "joy_btn.so"
        src.write_text(_BTN_CPP.replace("__HEADER__", str(ROOT / "unoq_sketch" / "exo_joy_button.h")))
        subprocess.run(
            ["c++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", str(src), "-o", str(so)],
            check=True,
        )
        cls.lib = c.CDLL(str(so))
        cls.lib.btn_step.argtypes = [c.c_int, c.c_uint32, c.c_int]
        cls.lib.btn_step.restype = c.c_int

    def setUp(self):
        self.lib.btn_reset()

    def test_mcu_short_press_bounce_long_press_and_repeated_presses(self):
        # 1) Contact bounce (< 30 ms): emits nothing
        self.assertEqual(self.lib.btn_step(1, 100, 1), 0)
        self.assertEqual(self.lib.btn_step(0, 120, 1), 0)

        # 2) Short press (120 ms hold, released at 320 ms): emits SELECT ONLY on release
        for t in range(200, 320, 20):
            self.assertEqual(self.lib.btn_step(1, t, 1), 0)
        self.assertEqual(self.lib.btn_step(0, 320, 1), 1)  # JoyButtonEvent::Select

        # 3) Repeated short press immediately after (deferred 1 tick by busy slot)
        self.assertEqual(self.lib.btn_step(1, 360, 1), 0)
        self.assertEqual(self.lib.btn_step(1, 420, 1), 0)
        self.assertEqual(self.lib.btn_step(0, 440, 0), 0)  # Busy slot defers SELECT
        self.assertEqual(self.lib.btn_step(0, 460, 1), 1)  # Emitted on next poll

        # 4) Long press (>= 1000 ms): emits HOME at 1000 ms and NEVER emits SELECT on release
        events = []
        for t in range(500, 1900, 20):
            ev = self.lib.btn_step(1, t, 1)
            if ev:
                events.append((t, ev))
        self.assertEqual(events, [(1500, 2)])  # JoyButtonEvent::Home at t=500+1000
        self.assertEqual(self.lib.btn_step(0, 1900, 1), 0)  # NO SELECT on release!

        # 5) Short press immediately after long press works normally
        self.assertEqual(self.lib.btn_step(1, 2000, 1), 0)
        self.assertEqual(self.lib.btn_step(1, 2060, 1), 0)
        self.assertEqual(self.lib.btn_step(0, 2080, 1), 1)  # SELECT

        # 6) 5000 ms stuck press triggers HOME at +1000ms and StuckFault at +5000ms
        self.lib.btn_reset()
        ev_stuck = []
        for t in range(100, 5200, 20):
            ev = self.lib.btn_step(1, t, 1)
            if ev:
                ev_stuck.append((t, ev))
        self.assertEqual(ev_stuck, [(1100, 2), (5100, 3)])

    def test_atlas_globe_menu_hints_and_return_to_home(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                h = ui.handheld
                h.go(Screen.ATLAS)

                # Check GPU-active control hint
                h.atlas_gpu_active = True
                disp_gpu = TFTDisplay(handheld=True)
                ui.render(disp_gpu)
                gpu_texts = [op[5] for op in disp_gpu.ops if op[0] == "t"]
                self.assertTrue(any("Hold Joy: Home" in txt for txt in gpu_texts), gpu_texts)

                # Check vector fallback control hint
                h.atlas_gpu_active = False
                disp_vec = TFTDisplay(handheld=True)
                ui.render(disp_vec)
                vec_texts = [op[5] for op in disp_vec.ops if op[0] == "t"]
                self.assertTrue(any("Hold Joy: Home" in txt for txt in vec_texts), vec_texts)

                # Short press (SELECT) on globe still opens site browser without returning Home
                ui.handle_action(Action.SELECT)
                self.assertEqual(ui.current_screen, Screen.ATLAS)
                self.assertEqual(h.page, 1)

                # Exploration Menu has explicit "Return to Home" option and navigates Home
                h.page = 2
                disp_menu = TFTDisplay(handheld=True)
                ui.render(disp_menu)
                menu_texts = [op[5] for op in disp_menu.ops if op[0] == "t"]
                self.assertIn("Return to Home", menu_texts)
                home_target = [t for t in h.targets if t[-1] == "home"]
                self.assertTrue(home_target)
                h.activate("home")
                self.assertEqual(ui.current_screen, Screen.HOME)
                self.assertFalse(h.atlas_sites)

                # Re-enter ATLAS globe, rotate with joystick (stays on ATLAS), then long press -> HOME
                h.go(Screen.ATLAS)
                h.atlas_gpu_active = True
                lon0 = h.atlas_lon
                ui.handle_action(Action.RIGHT)
                self.assertNotEqual(h.atlas_lon, lon0)
                self.assertEqual(ui.current_screen, Screen.ATLAS)

                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.HOME)
                self.assertEqual(h.page, 0)
                self.assertFalse(h.atlas_sites)
            finally:
                ui.close()

    def test_atlas_spi3_stream_terminates_and_releases_viewport_on_home(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            with patch.object(BridgeLink, "_worker"):
                link = BridgeLink(encoder_enabled=True)
            try:
                link._new_session()
                link.sending = True
                link.confirmed = True
                enc = link.encoder
                enc.spi3_enabled = True
                # Stale touch layout must NEVER drop HOME action
                link.touch_layouts[999] = (ui.handheld.view_number + 5, ui.handheld.context(), ())

                ui.handheld.go(Screen.ATLAS)
                ui.handheld.atlas_gpu_active = True
                pkts = enc.frame(ui)
                self.assertTrue(pkts)
                enc.acknowledge(1)
                self.assertGreater(enc.atlas_token, 0)

                started = threading.Event()
                aborted = threading.Event()

                class FakeDev:
                    def __init__(self, *a):
                        pass
                    def close(self):
                        pass

                class FakeRen:
                    def __enter__(self):
                        return self
                    def __exit__(self, *a):
                        pass
                    def render(self, *a, **kw):
                        return bytes(320 * 159 * 2), None

                class FakeSender:
                    def __init__(self, *a):
                        self.last = type("R", (), {"seq": 1, "present_us": 45000})()
                        self.sent_seq = 1
                    def wait_idle(self):
                        pass
                    def send(self, raw, codec, token, cancel):
                        started.set()
                        deadline = time.monotonic() + 1.0
                        while time.monotonic() < deadline:
                            if cancel():
                                aborted.set()
                                return None
                            time.sleep(0.005)
                        return 100
                    def wait_presented(self, *a, **kw):
                        return self.last

                with patch("exo_render.atlas_stream.Sender", FakeSender):
                    stream = AtlasStream(
                        key=0x12345678,
                        device_factory=FakeDev,
                        renderer_factory=FakeRen,
                    )
                    try:
                        link.spi3 = stream
                        stream.update(ui, enc, True)
                        self.assertTrue(started.wait(1.0), "SPI3 send did not start")

                        # Trigger MCU HOME event via real BridgeLink action dispatch (even with stale touch_layouts)
                        self.assertTrue(link._event("action", enc.session, 998, "HOME", 1))
                        link.update(ui, dirty=False)
                        self.assertEqual(link.suppressed_actions, 0)

                        self.assertEqual(ui.current_screen, Screen.HOME)
                        self.assertTrue(aborted.wait(1.0), "SPI3 active chunk transfer was not aborted on HOME")
                        self.assertIsNone(stream.view)

                        # Next encoded frame is FULL HOME and releases atlas_token cleanly
                        home_pkts = enc.frame(ui)
                        hdr = json.loads(home_pkts[0])
                        self.assertEqual(hdr["body"]["screen"], "HOME")
                        self.assertEqual(hdr["body"]["mode"], "FULL")
                        enc.acknowledge(hdr["body"]["frame_id"])
                        self.assertEqual(enc.atlas_token, 0)
                        self.assertEqual(enc.atlas_grant_id, 0)
                    finally:
                        link.spi3 = None
                        stream.close()
            finally:
                link.close()
                ui.close()

    def test_universal_home_shortcut_respects_auth_and_safety_workflows(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(
                storage_path=str(Path(folder) / "wp.json"),
                pin_path=str(Path(folder) / "pin.json"),
                handheld=True,
            )
            try:
                h = ui.handheld

                # Allowed across normal applications (e.g. NAVIGATION, MISSION_AI, STATUS, Quick Settings)
                for scr in (Screen.NAVIGATION, Screen.LUNAR_NAV, Screen.MISSION_AI, Screen.RESOURCE_GUARD, Screen.STATUS):
                    h.go(scr)
                    ui.handle_action(Action.HOME)
                    self.assertEqual(ui.current_screen, Screen.HOME)

                h.go(Screen.HOME)
                h.overlay = "settings"
                ui.handle_action(Action.HOME)
                self.assertIsNone(h.overlay)
                self.assertEqual(ui.current_screen, Screen.HOME)

                # Blocked on STARTUP and PIN_LOCK
                h.go(Screen.STARTUP)
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.STARTUP)

                h.go(Screen.PIN_LOCK)
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.PIN_LOCK)

                # Blocked during PIN change wizard
                h.go(Screen.STATUS)
                h.page = 6
                h.pin_edit_stage = 1
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.STATUS)
                self.assertEqual(h.pin_edit_stage, 1)

                # Blocked during active compass calibration
                h.go(Screen.STATUS)
                h.page = 4
                h.cal_step = 2
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.STATUS)
                self.assertEqual(h.cal_step, 2)

                # Blocked when a safety-critical confirmation modal (power/delete) is active
                h.go(Screen.NAVIGATION)
                h.modal = "power"
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.NAVIGATION)
                self.assertEqual(h.modal, "power")
            finally:
                ui.close()


if __name__ == "__main__":
    unittest.main()
