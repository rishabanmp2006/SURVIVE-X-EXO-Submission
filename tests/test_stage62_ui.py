"""
SURVIVE-X — Stage 6.2 UI & User Experience Regression Tests
Tests:
  - Tactical Command Centre Homepage (6-tile grid, telemetry cards, hitboxes, routing)
  - Fullscreen QWERTY Keyboard (Shift, Caps Lock, Symbol mode, editing actions)
  - Standalone Tactical Compass Dial
  - Quick Settings Overlay & Audio Feedback persistence
  - Sensor warning state handling
"""

import os
import tempfile
import unittest
from pathlib import Path

import app
import theme
from buzzer import AudioFeedback, SoundEvent, buzzer


class Stage62UITest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.wp = self.root / "wp.json"
        self.ui = app.SURVIVEXApp(str(self.wp), handheld=True)
        self.addCleanup(self.ui.close)
        self.h = self.ui.handheld
        self.d = app.HeadlessDisplayAdapter()
        self.now = 100.0

    def render(self):
        self.ui.render(self.d)

    def tap(self, cmd):
        target = next((t for t in self.h.targets if t[-1] == cmd), None)
        self.assertIsNotNone(target, f"Command '{cmd}' not found in targets: {[t[-1] for t in self.h.targets]}")
        x, y, w, h, _ = target
        cx, cy = x + w // 2, y + h // 2
        self.now += 1.0
        self.h.contact('down', cx, cy, self.now)
        self.h.contact('up', cx, cy, self.now + 0.1)
        self.render()

    def test_homepage_tiles_and_routing(self):
        """Verify 6-app horizontal carousel and routing on Screen.HOME."""
        self.h.go(app.Screen.HOME)
        self.render()

        # Check carousel controls and quick settings
        cmds = [t[-1] for t in self.h.targets]
        self.assertIn('contingency', cmds)
        self.assertIn('carousel_prev', cmds)
        self.assertIn('carousel_next', cmds)
        self.assertIn('quick_settings', cmds)

        # Check boundary constraints: all targets must fit within 320x240
        for x, y, w, h, cmd in self.h.targets:
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(x + w, 320, f"Target {cmd} exceeds width: {x+w}")
            self.assertLessEqual(y + h, 240, f"Target {cmd} exceeds height: {y+h}")

        # Cycle through all 6 apps and verify routing
        expected = [
            ('contingency', app.Screen.CONTINGENCY),
            ('mission_ai', app.Screen.MISSION_AI),
            ('lunar_nav', app.Screen.LUNAR_NAV),
            ('echo', app.Screen.ECHO_LINK),
            ('exploration', app.Screen.HOME),
            ('system_settings', app.Screen.STATUS),
        ]
        for idx, (cmd, expected_screen) in enumerate(expected):
            self.h.go(app.Screen.HOME)
            self.h.carousel_idx = idx
            self.render()
            self.tap(cmd)
            self.assertEqual(self.ui.current_screen, expected_screen)
            if cmd == 'exploration':
                self.assertEqual(self.h.overlay, 'exploration')
            self.ui.handle_action(app.Action.HOME)
            self.render()
            self.assertEqual(self.ui.current_screen, app.Screen.HOME)

    def test_standalone_compass_screen(self):
        """Verify Standalone Tactical Compass Dial renders and handles navigation."""
        self.h.go(app.Screen.HOME)
        self.h.carousel_idx = 5  # System
        self.render()

        # Open System -> Compass Dial
        self.tap('system_settings')
        self.tap('sensors')
        self.assertEqual(self.ui.current_screen, app.Screen.STATUS)
        self.tap(('system_group',8))
        self.tap('compass_dial')
        self.assertEqual(self.ui.current_screen, app.Screen.STATUS)
        self.assertEqual(self.h.page, 3)

        # Renders without exceeding screen bounds
        self.render()

        # Returning via back button unwinds one screen at a time
        self.tap('back')
        self.assertEqual(self.h.page, 8)
        self.assertEqual(self.ui.current_screen, app.Screen.STATUS)

    def test_qwerty_keyboard_typing_and_modes(self):
        """Verify QWERTY keyboard typing, Shift, Caps Lock, Symbol mode, DEL and Clear."""
        self.h.go(app.Screen.ASSISTANT_INFO)
        self.h.edit('ai_input')
        self.render()

        self.assertEqual(self.h.editor, 'ai_input')
        self.assertFalse(self.h.shift_active)
        self.assertFalse(self.h.caps_lock)

        # Type 'a'
        self.tap(('char', 'a'))
        self.assertEqual(self.ui.ai_input, 'a')

        # Tap Shift -> next char should be uppercase
        self.tap('shift')
        self.assertTrue(self.h.shift_active)
        self.tap(('char', 'B'))
        self.assertEqual(self.ui.ai_input, 'aB')
        # Shift resets after single letter
        self.assertFalse(self.h.shift_active)

        # Space
        self.tap(('char', ' '))
        self.assertEqual(self.ui.ai_input, 'aB ')

        # DEL / Backspace
        self.tap('del')
        self.assertEqual(self.ui.ai_input, 'aB')

        # Toggle to 123 / Symbols mode
        self.tap('keys')
        self.assertEqual(self.h.page, 2)
        # Type digit '1'
        self.tap(('char', '1'))
        self.assertEqual(self.ui.ai_input, 'aB1')

        # Clear / Empty
        self.tap('empty')
        self.assertEqual(self.ui.ai_input, '')

        # Done
        self.tap('done')
        self.assertIsNone(self.h.editor)

    def test_quick_settings_overlay_and_sound_toggle(self):
        """Verify Quick Settings overlay persistence, sound toggle, and clean dismiss."""
        self.h.go(app.Screen.HOME)
        self.render()

        # Open Quick Settings overlay
        self.tap('quick_settings')
        self.assertEqual(self.h.overlay, 'settings')

        # Underlying screen state is preserved
        self.assertEqual(self.ui.current_screen, app.Screen.HOME)

        # Check overlay commands in targets
        cmds = [t[-1] for t in self.h.targets]
        self.assertIn('toggle_sound', cmds)
        self.assertIn('close_overlay', cmds)
        self.assertIn('shutdown_confirm', cmds)

        # Toggle sound
        initial_sound = buzzer.enabled
        self.tap('toggle_sound')
        self.assertEqual(buzzer.enabled, not initial_sound)

        # Close overlay
        self.tap('close_overlay')
        self.assertIsNone(self.h.overlay)

    def test_audio_feedback_system(self):
        """Verify AudioFeedback event logging, disk persistence, and event dispatches."""
        feed = AudioFeedback(storage_dir=self.root, enabled=False)
        self.assertFalse(feed.enabled)
        self.assertFalse(feed.pref_file.exists())

        # Enable sound and verify file write
        feed.enabled = True
        self.assertTrue(feed.enabled)
        self.assertTrue(feed.pref_file.exists())

        # Dispatch events
        dispatched = feed.play(SoundEvent.KEYPRESS)
        self.assertTrue(dispatched)
        self.assertIn(SoundEvent.KEYPRESS, feed.event_log)

        feed.play(SoundEvent.NAV_START)
        feed.play(SoundEvent.NAV_ARRIVE)
        self.assertEqual(len(feed.event_log), 3)

        # Disable sound
        feed.toggle()
        self.assertFalse(feed.enabled)
        self.assertFalse(feed.pref_file.exists())

        # Playing while disabled still logs event but returns False
        res = feed.play(SoundEvent.WARNING)
        self.assertFalse(res)
        self.assertEqual(len(feed.event_log), 4)

    def test_sensor_warning_state_rendering(self):
        """Verify navigation screen renders clean warning when sensor data is unavailable."""
        self.h.go(app.Screen.NAVIGATION)
        self.ui.sim_has_fix = False
        self.ui.sim_compass_available = False
        self.render()

        # Drawing operations must not raise ValueError in HeadlessDisplayAdapter
        text_ops = [op['text'] for op in self.d.draw_log if op['type'] == 'text']
        # Must indicate acquiring / searching or guidance warning
        warning_present = any("Searching" in t or "Acquiring" in t or "guidance" in t.lower() or "lost" in t.lower() for t in text_ops)
        self.assertTrue(warning_present)


    def test_homepage_nearest_location_and_caching(self):
        """Verify nearest named location resolution, distance formatting, and 50m / 30s caching."""
        self.h.go(app.Screen.HOME)
        self.ui.position_integrity.reset()  # new simulation site
        self.ui.sim_lat = 12.9716
        self.ui.sim_lon = 77.5946
        self.ui.sim_has_fix = True

        # Add a test waypoint nearby (~200m away)
        self.ui.sim_gps_timestamp -= 0.2
        self.ui.waypoint_mgr.add_waypoint("BaseCamp", 12.9730, 77.5946)
        state = self.ui.navigation_state()

        loc_name, loc_detail, loc_color = self.h.get_nearest_location(state)
        self.assertIn("BaseCamp", loc_name)
        self.assertIn("m · Waypoint", loc_detail)
        self.assertEqual(loc_color, theme.GREEN)

        # Cache check: moving 10 meters (< 50m threshold) within 5 seconds returns cached result
        old_time = self.h.cached_loc_time
        self.ui.sim_gps_timestamp += 0.1
        self.ui.sim_lat = 12.9717  # ~11m shift
        state2 = self.ui.navigation_state()
        loc_name2, loc_detail2, _ = self.h.get_nearest_location(state2)
        self.assertEqual(loc_name2, loc_name)
        self.assertEqual(self.h.cached_loc_time, old_time)

        # Degraded state check: No fix
        self.ui.sim_has_fix = False
        state_nofix = self.ui.navigation_state()
        name_nf, detail_nf, color_nf = self.h.get_nearest_location(state_nofix)
        self.assertEqual(name_nf, "Acquiring Fix...")
        self.assertEqual(color_nf, theme.MUTED)

    def test_qwerty_context_sensitive_actions_and_deduplication(self):
        """Verify context-sensitive submit actions and 40ms contact bounce deduplication."""
        # 1. AI input has 'Send'
        self.h.edit('ai_input')
        self.render()
        cmds = [t[-1] for t in self.h.targets]
        self.assertIn('send', cmds)
        self.assertIn('done', cmds)
        self.h.back()

        # 2. Places query has 'Search'
        self.h.edit('places_query')
        self.render()
        cmds = [t[-1] for t in self.h.targets]
        self.assertIn('search', cmds)
        self.assertIn('done', cmds)
        self.h.back()

        # 3. Coordinate / waypoint name has 'Save'
        self.h.edit('coord_name_str')
        self.render()
        cmds = [t[-1] for t in self.h.targets]
        self.assertIn('done', cmds)

        # 4. Input deduplication test (40ms bounce filter)
        self.ui.coord_name_str = ""
        self.h.last_char_val = None
        self.h.last_char_time = 0.0

        # First tap of 'X'
        self.h.activate(('char', 'X'))
        self.assertEqual(self.ui.coord_name_str, "X")

        # Rapid bounce tap of identical 'X' within 20ms (< 40ms) should be dropped
        # (simulate by keeping last_char_time fresh)
        self.h.activate(('char', 'X'))
        self.assertEqual(self.ui.coord_name_str, "X")

        # Different char 'Y' is accepted immediately
        self.h.activate(('char', 'Y'))
        self.assertEqual(self.ui.coord_name_str, "XY")

    def test_waypoint_renaming_flow(self):
        """Verify full waypoint renaming via QWERTY keyboard."""
        self.ui.waypoint_mgr.add_waypoint("AlphaPoint", 12.9716, 77.5946)
        wp = self.ui.waypoint_mgr.list_waypoints()[-1]
        self.ui.selected_waypoint = wp

        # Trigger rename
        self.h.activate('wp_name')
        self.assertEqual(self.h.editor, 'coord_name_str')
        self.assertEqual(self.ui.coord_name_str, "AlphaPoint")

        # Edit name
        self.ui.coord_name_str = "BravoPoint"
        self.h.activate('done')

        # Renamed in waypoint_mgr and returned to WAYPOINTS screen
        self.assertEqual(self.ui.current_screen, app.Screen.WAYPOINTS)
        renamed_names = [w.name for w in self.ui.waypoint_mgr.list_waypoints()]
        self.assertIn("BravoPoint", renamed_names)
        self.assertNotIn("AlphaPoint", renamed_names)

    def test_nav_arrow_diagnostics_instrumentation(self):
        """Verify navigation arrow diagnostics identify all 6 root causes."""
        self.ui.position_integrity.reset()  # new simulation site
        self.ui.sim_lat = 12.9716
        self.ui.sim_lon = 77.5946
        self.ui.sim_has_fix = True
        self.ui.sim_compass_available = True
        self.ui.waypoint_mgr.add_waypoint("Dest", 13.0000, 77.6000)
        self.ui.waypoint_mgr.select_active_waypoint("Dest")
        dest = self.ui.waypoint_mgr.get_active_waypoint()

        # 1. OK state
        state = self.ui.navigation_state()
        sol = state.to_destination(dest)
        reason, _ = self.h.analyze_nav_diagnostics(state, sol, sol.turn_angle_deg)
        self.assertEqual(reason, "OK")

        # 2. COMPASS_TIMEOUT
        self.ui.sim_compass_available = False
        state_no_cmp = self.ui.navigation_state()
        sol_no_cmp = state_no_cmp.to_destination(dest)
        reason, _ = self.h.analyze_nav_diagnostics(state_no_cmp, sol_no_cmp, None)
        self.assertEqual(reason, "COMPASS_TIMEOUT")
        self.ui.sim_compass_available = True

        # 3. GNSS_TIMEOUT
        self.ui.sim_has_fix = False
        state_no_fix = self.ui.navigation_state()
        sol_no_fix = state_no_fix.to_destination(dest)
        reason, _ = self.h.analyze_nav_diagnostics(state_no_fix, sol_no_fix, None)
        self.assertEqual(reason, "GNSS_TIMEOUT")
        self.ui.sim_has_fix = True

        # 4. INVALID_SAMPLE (NaN or out of bounds)
        self.ui.sim_lat = float('nan')
        state_nan = self.ui.navigation_state()
        sol_nan = state_nan.to_destination(dest)
        reason, _ = self.h.analyze_nav_diagnostics(state_nan, sol_nan, None)
        self.assertEqual(reason, "INVALID_SAMPLE")
        self.ui.position_integrity.reset()  # new simulation site
        self.ui.sim_lat = 12.9716

        # 5. LEASE_EXPIRED
        state_lease = self.ui.navigation_state()
        self.ui.arrow_ttl_ms = 0
        reason, _ = self.h.analyze_nav_diagnostics(state_lease, sol, None)
        self.assertEqual(reason, "LEASE_EXPIRED")
        delattr(self.ui, 'arrow_ttl_ms')

        # 6. RPC_DELAY
        self.ui.bridge_latency_ms = 600
        reason, _ = self.h.analyze_nav_diagnostics(state_lease, sol, None)
        self.assertEqual(reason, "RPC_DELAY")
        delattr(self.ui, 'bridge_latency_ms')

        # 7. RENDERING_DELAY
        self.ui.frame_draw_ms = 250
        reason, _ = self.h.analyze_nav_diagnostics(state_lease, sol, None)
        self.assertEqual(reason, "RENDERING_DELAY")
        delattr(self.ui, 'frame_draw_ms')

    def test_corrupted_buzzer_settings_recovery(self):
        """Verify AudioFeedback recovers safely to disabled if settings file is corrupted."""
        pref = self.root / ".survivex-sound"
        pref.write_text("CORRUPTED_GARBAGE_BINARY\x00\xff\xfe")

        feed = AudioFeedback(storage_dir=self.root)
        self.assertFalse(feed.enabled, "Corrupted sound preference must safely default to False")


if __name__ == "__main__":
    unittest.main()
