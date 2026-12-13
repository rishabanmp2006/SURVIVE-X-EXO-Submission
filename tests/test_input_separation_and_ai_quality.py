"""Focused tests for Task A (Joystick vs Encoder separation) & Task B (Knowledge AI quality)."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ai_worker
import app as exo_app
import exo_reference
import exo_retrieval
import exo_radar_panel as radar_panel
from hardware_sensors import LiveSensors
from navigation import GPSReading, SensorMode
from wokwi.display_adapter import TFTDisplay, rgb565


def _render_ops(ui):
    d = TFTDisplay(handheld=True)
    ui.render(d)
    return d.ops


def _focus_btn(ui, cmd):
    _render_ops(ui)
    cmds = [t[-1] for t in ui.handheld.targets]
    idx = cmds.index(cmd)
    ui.handheld.focus = idx
    return idx


class InputSeparationTests(unittest.TestCase):
    def _make_app(self, tmpdir):
        t = Path(tmpdir)
        now = time.time()
        sens = LiveSensors(clock=lambda: now)
        sens._gps = GPSReading(12.9121, 77.6446, accuracy_m=8.0, timestamp=now, sensor_mode=SensorMode.LIVE_GNSS)
        ui = exo_app.SURVIVEXApp(
            storage_path=str(t / "wp.json"),
            db_path=str(ROOT / "places_bengaluru.db"),
            live_sensors=sens,
            handheld=True,
            pin_path=t / "pin.json",
            boot_sequence=False,
        )
        ui.sensor_mode = SensorMode.LIVE_GNSS
        ui.unlocked = True
        return ui

    def test_knowledge_and_mission_ai_scroll_vs_button_focus_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            ui = self._make_app(tmp)
            hh = ui.handheld
            hh.go(exo_app.Screen.ASSISTANT_INFO)
            # Populate multi-turn Knowledge AI conversation
            cid = ui.ai_store.create_conversation("knowledge", "Orbit test")
            ui.knowledge_conv_id = cid
            for i in range(6):
                q = f"Question {i}: explain orbital mechanics and communications."
                a = f"Answer {i}: telemetry uses radio frequencies with clean buffering across passes."
                ui.ai_store.add_message(cid, "You", q)
                ui.ai_store.add_message(cid, "AI", a, ["NASA-BSF-10-1"])
                ui.knowledge_messages.extend([("You", q), ("AI", a)])
            _render_ops(ui)
            self.assertEqual(ui.ai_scroll, 0)
            init_focus = hh.focus

            # Encoder CCW scrolls conversation up WITHOUT changing button focus
            ui.handle_action(exo_app.Action.ENC_CCW)
            ui.handle_action(exo_app.Action.ENC_CCW)
            _render_ops(ui)
            self.assertGreater(ui.ai_scroll, 0)
            self.assertEqual(hh.focus, init_focus)

            # Streaming arrival must not snap user's scrolled-up viewport back to 0
            saved_scroll = ui.ai_scroll
            ui.ai.status = "GENERATING"
            ui.ai.streaming_text = "Streaming line one.\nStreaming line two.\nStreaming line three."
            _render_ops(ui)
            self.assertGreaterEqual(ui.ai_scroll, saved_scroll)
            ui.ai.status = "READY"
            ui.ai.streaming_text = ""

            # Joystick RIGHT/LEFT moves action buttons independently WITHOUT changing ai_scroll
            before_scroll = ui.ai_scroll
            ui.handle_action(exo_app.Action.RIGHT)
            _render_ops(ui)
            self.assertEqual(ui.ai_scroll, before_scroll)
            self.assertNotEqual(hh.focus, init_focus)

            # Same separation in Mission AI Ask page
            hh.go(exo_app.Screen.MISSION_AI)
            hh.page = 1
            for i in range(5):
                ui.mission_messages.extend([(f"You", f"Mission question {i}?"), ("AI", f"Mission answer {i} details.")])
            _render_ops(ui)
            hh.focus = 1
            ui.handle_action(exo_app.Action.ENC_CCW)
            _render_ops(ui)
            self.assertGreater(hh.mission_scroll, 0)
            self.assertEqual(hh.focus, 1)

            # ENC_PRESS returns Back to Mission AI hub / Home
            ui.handle_action(exo_app.Action.ENC_PRESS)
            self.assertEqual(hh.page, 0)

    def test_radar_encoder_marker_selection_vs_joystick_controls_and_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            ui = self._make_app(tmp)
            hh = ui.handheld
            hh.go(exo_app.Screen.LUNAR_NAV)
            ui.radar.change("demo", {})
            ui.radar.change("range", {"value": 2000})
            ops = _render_ops(ui)

            # Verify markers populated cleanly and bottom buttons include explicit Details
            markers = list(hh.radar_markers)
            self.assertGreater(len(markers), 1)
            btn_cmds = [t[-1] for t in hh.targets if not (isinstance(t[-1], tuple) and t[-1][0] == "exo_r_spot")]
            self.assertIn("exo_r_details", btn_cmds)

            # Initial zoom and button focus are untouched by encoder rotation
            init_range = ui.radar.snapshot()["range"]
            hh.focus = btn_cmds.index(("exo_edit", "radar_search"))
            start_focus = hh.focus

            ui.handle_action(exo_app.Action.ENC_CW)
            ops = _render_ops(ui)
            first_key = hh.selected_marker_key
            self.assertIsNotNone(first_key)
            self.assertEqual(hh.focus, start_focus)
            self.assertEqual(ui.radar.snapshot()["range"], init_range)

            # Verify CYAN highlight circle and white markers present in ops
            cyan565 = rgb565(radar_panel.CYAN)
            white565 = rgb565((255, 255, 255))
            self.assertTrue(any(op[0] == "r" and op[5] == white565 for op in ops))
            self.assertTrue(any(op[0] == "r" and op[5] == cyan565 for op in ops))

            # Turn encoder again -> picks next marker, still never changes zoom or focus
            ui.handle_action(exo_app.Action.ENC_CW)
            _render_ops(ui)
            second_key = hh.selected_marker_key
            self.assertNotEqual(second_key, first_key)
            self.assertEqual(hh.focus, start_focus)
            self.assertEqual(ui.radar.snapshot()["range"], init_range)

            # Async position micro-refresh keeps exact same selected_marker_key
            ui.radar.change("position", {"name": "Bengaluru micro", "lat": 12.96150, "lon": 77.57372, "body": "Earth", "source": "Manual"})
            _render_ops(ui)
            self.assertEqual(hh.selected_marker_key, second_key)

            # Joystick UP/DOWN navigates UI buttons only (does NOT change range or pick markers)
            ui.handle_action(exo_app.Action.UP)
            _render_ops(ui)
            self.assertEqual(ui.radar.snapshot()["range"], init_range)
            focused_cmd = hh.targets[hh.focus][-1]
            self.assertFalse(isinstance(focused_cmd, tuple) and focused_cmd[0] == "exo_r_spot")

            # Explicit Details button opens Location Details for encoder-selected marker
            _focus_btn(ui, "exo_r_details")
            ui.handle_action(exo_app.Action.SELECT)
            _render_ops(ui)
            self.assertEqual(hh.page, 2)
            self.assertEqual(hh.radar_detail["name"], second_key[-1])

            # ENC_PRESS returns Back to Radar scope with selection preserved
            ui.handle_action(exo_app.Action.ENC_PRESS)
            self.assertEqual(hh.page, 0)

    def test_other_screens_ignore_or_scroll_encoder_without_touching_focus(self):
        with tempfile.TemporaryDirectory() as tmp:
            ui = self._make_app(tmp)
            hh = ui.handheld

            # Settings menu: encoder rotation does not move joystick focus
            hh.go(exo_app.Screen.STATUS)
            hh.page = 9
            _render_ops(ui)
            hh.focus = 1
            ui.handle_action(exo_app.Action.ENC_CW)
            self.assertEqual(hh.focus, 1)

            # Joystick Cal remains accessible via Security & controls (Settings -> More)
            _focus_btn(ui, "settings_more")
            ui.handle_action(exo_app.Action.SELECT)
            _focus_btn(ui, "joy_cal")
            ui.handle_action(exo_app.Action.SELECT)
            self.assertEqual(hh.page, 5)

            # AEGIS checklist: encoder advances checklist step without moving focus
            ui.aegis.flag_anomaly("EQUIPMENT_FAULT", "Test SXP-01", severity="HIGH", is_simulated=True)
            st_aegis = ui.aegis.evaluate()
            proc_id = (st_aegis.get("procedure") or st_aegis.get("alternatives", [{}])[0]).get("contingency_id")
            if proc_id:
                ui.aegis.select_procedure(proc_id)
            hh.go(exo_app.Screen.CONTINGENCY)
            hh.page = 1
            _render_ops(ui)
            f0 = hh.focus
            ui.handle_action(exo_app.Action.ENC_CW)
            self.assertGreaterEqual(hh.exo_index, 1)
            self.assertEqual(hh.focus, f0)

            # Black Box timeline: encoder scrolls timeline without moving focus
            ui.systems.event("Mission", "Event 1")
            ui.systems.event("Mission", "Event 2")
            hh.go(exo_app.Screen.BLACK_BOX)
            _render_ops(ui)
            f0 = hh.focus
            ui.handle_action(exo_app.Action.ENC_CW)
            self.assertGreaterEqual(hh.exo_index, 1)
            self.assertEqual(hh.focus, f0)

            # ATLAS & ODYSSEY mappings preserved untouched
            hh.go(exo_app.Screen.ATLAS)
            z0 = hh.atlas_zoom
            ui.handle_action(exo_app.Action.ENC_CW)
            self.assertGreater(hh.atlas_zoom, z0)
            ui.handle_action(exo_app.Action.HOME)
            self.assertEqual(ui.current_screen, exo_app.Screen.HOME)

            hh.go(exo_app.Screen.ODYSSEY)
            _render_ops(ui)
            ui.handle_action(exo_app.Action.SELECT)
            t0 = hh.descent.throttle
            ui.handle_action(exo_app.Action.ENC_CW)
            self.assertGreater(hh.descent.throttle, t0)


class KnowledgeAIQualityTests(unittest.TestCase):
    def test_prompt_and_retrieval_improvements(self):
        self.assertNotIn("state the limitation clearly", ai_worker.EXO_KNOWLEDGE_PROMPT)
        ret = exo_retrieval.ScopedRetrievalEngine()

        # Deterministic fast NASA reference answers
        sci_suit = exo_reference.science("What is a spacesuit used for?")
        self.assertIsNotNone(sci_suit)
        self.assertIn("oxygen", sci_suit["answer"].lower())

        sci_blk = exo_reference.science("What happens during a communication blackout?")
        self.assertIsNotNone(sci_blk)
        self.assertIn("radio", sci_blk["answer"].lower())

        # Improved FTS retrieval hits mechanism & secondary NASA handbook corpus cleanly
        co2 = ret.search_space("How does a spacecraft remove carbon dioxide?", limit=2, max_chars=720)
        self.assertTrue(co2.evidence_available)
        self.assertEqual(co2.passages[0].doc_id, "NTRS-20090029352")

        elec = ret.search_space("How do spacecraft generate electricity?", limit=2, max_chars=720)
        self.assertTrue(elec.evidence_available)
        self.assertTrue(any(p.doc_id.startswith("NASA-BSF-") for p in elec.passages))

        # Genuine missing evidence remains abstained
        missing = ret.search_space("recipe for chocolate cake", limit=2, max_chars=720)
        self.assertFalse(missing.evidence_available)


if __name__ == "__main__":
    unittest.main()
