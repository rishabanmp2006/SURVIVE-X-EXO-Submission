"""Exercise the host event boundary using the physical bridge event schema."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from app import Action, Screen, SURVIVEXApp
from unoq_bridge import BridgeLink
from wokwi.display_adapter import TFTDisplay
from exo_systems import landmarks


class InputTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ui=SURVIVEXApp(storage_path=str(Path(folder.name)/"wp.json"),handheld=True)
        self.addCleanup(self.ui.close)
        with patch.object(BridgeLink,"_worker"):
            self.link=BridgeLink()
        self.addCleanup(self.link.close)
        self.link._new_session()
        self.link.sending=True
        self.link.peripheral_status={"joy":2,"enc":2}
        self.panel=self.ui.handheld

    def frame(self,screen):
        self.panel.go(screen)
        self.ui.render(TFTDisplay(handheld=True))
        self.link.touch_layouts[1]=self.link._touch_layout(self.ui)

    def emit(self,action,seq,session=None):
        self.link._event("action",session or self.link.encoder.session,1,action,seq)

    def test_fast_reversal_duplicate_and_stale_frame(self):
        self.frame(Screen.HOME)
        for seq,action in enumerate(["RIGHT"]*16+["LEFT"]*4,1):
            self.emit(action,seq)
        self.emit("LEFT",20)
        self.link.update(self.ui)
        self.assertEqual(self.panel.carousel_idx,12 % len(self.panel._carousel_apps(self.ui)))
        self.assertLess(self.panel.carousel_anim,0)
        self.emit("SELECT",21)
        self.emit("DOWN",22)
        self.link.update(self.ui)
        self.assertEqual(self.ui.current_screen,Screen.CONTINGENCY)
        self.assertEqual(self.panel.carousel_idx, 0)
        self.assertEqual(self.panel.focus,0)
        self.assertEqual(self.link.suppressed_actions,1)
        self.emit("BACK",23,"obsolete")
        self.link.update(self.ui)
        self.assertEqual(self.ui.current_screen,Screen.CONTINGENCY)

    def test_carousel_retargets_and_snaps_with_stable_hitboxes(self):
        self.frame(Screen.HOME)
        original = [target[:4] for target in self.panel.targets]
        with patch("handheld.time.monotonic", return_value=100):
            self.ui.handle_action(Action.RIGHT)
            self.ui.handle_action(Action.LEFT)
            self.assertEqual(self.panel.carousel_idx, 0)
            self.assertEqual(self.panel.carousel_offset(100), 0)
            self.ui.handle_action(Action.RIGHT)
            positions = [self.panel.carousel_offset(t) for t in (100, 100.04, 100.08, 100.12, 100.17)]
            self.assertEqual(positions, sorted(positions, reverse=True))
            self.assertEqual(positions[-1], 0)
            self.ui.render(TFTDisplay(handheld=True))
            self.assertEqual(original, [target[:4] for target in self.panel.targets])
            self.assertEqual(self.panel.targets[self.panel.focus][-1], "mission_ai")

    def test_carousel_tft_alignment_through_reversal(self):
        import json
        from tests.test_stage6641_compass_reliability import _rasterize_ops_to_rgb565
        from wokwi.display_adapter import IncrementalEncoder
        import theme

        self.frame(Screen.HOME)
        self.panel.carousel_idx = 2
        encoder = IncrementalEncoder()
        pixels = None
        # Exercise the widest title in both directions and interrupt at 40 ms.
        for elapsed, step in ((0,1),(.02,0),(.04,0),(.041,-1),(.08,0),(.12,0),(.16,0),(.21,0)):
            with patch("handheld.time.monotonic",return_value=100+elapsed):
                if step:
                    self.panel.shift_carousel(step)
                display = TFTDisplay(handheld=True)
                with patch.object(theme, "draw_icon", wraps=theme.draw_icon) as icons:
                    self.ui.render(display)
                hero = next(call for call in icons.call_args_list if call.kwargs.get("large"))
                texts = [op for op in display.ops if op[0]=="t" and op[2] in (137,159,181)]
                centers = [op[1]+3*op[3]*len(op[5]) for op in texts]
                self.assertEqual(len(centers),3)
                self.assertEqual(set(centers),{hero.args[2]})
                packet = encoder.frame(self.ui)
                if packet:
                    meta = json.loads(packet[0])["body"]
                    self.assertEqual(meta["mode"],"FULL" if pixels is None else "DELTA")
                    ops = []
                    for record in packet[1:-1]:
                        batch = json.loads(json.loads(record)["body"]["payload"])
                        ops.extend(batch[1:] if batch[0]=="b" else [batch])
                    pixels = _rasterize_ops_to_rgb565(ops,pixels)
                    encoder.acknowledge(meta["frame_id"])
                self.assertEqual(pixels,_rasterize_ops_to_rgb565(display.ops))

    def test_encoder_menus_wrap_and_return_one_item(self):
        for screen in (Screen.STATUS,Screen.MISSION_AI,Screen.ASSISTANT_INFO,Screen.ECHO_LINK,Screen.RESOURCE_GUARD):
            self.frame(screen)
            count=len(self.panel.targets)
            for _ in range(count):self.ui.handle_action(Action.ENC_CW)
            self.assertEqual(self.panel.focus,0)
            self.ui.handle_action(Action.ENC_CCW)
            self.assertEqual(self.panel.focus,count-1)
            self.ui.handle_action(Action.ENC_CW)
            self.assertEqual(self.panel.focus,0)

    def test_document_bounds_and_guidance_sources(self):
        self.frame(Screen.MISSION_AI)
        self.panel.page=4
        self.panel.mission_doc_idx=0
        self.ui.render(TFTDisplay(handheld=True))
        for _ in range(500):self.ui.handle_action(Action.DOWN)
        self.assertEqual(self.panel.mission_doc_scroll,self.panel.doc_max_offset)
        for _ in range(500):self.ui.handle_action(Action.UP)
        self.assertEqual(self.panel.mission_doc_scroll,0)
        self.frame(Screen.LUNAR_NAV)
        self.ui.radar.change("demo",{})
        self.ui.handle_action(Action.UP)
        self.assertEqual(self.ui.radar.snapshot()["range"],500)
