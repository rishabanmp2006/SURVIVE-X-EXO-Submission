import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from app import Action, Screen, SURVIVEXApp
from exo_atlas import catalogue, project
from exo_render import Renderer, ROOT, texture
from unoq_bridge import BridgeLink
from wokwi.display_adapter import IncrementalEncoder, TFTDisplay


class AtlasTests(unittest.TestCase):
    def test_coordinates(self):
        sites = {s['name']: s for s in catalogue()}
        self.assertAlmostEqual(sites['Apollo 11']['lon'], 23.47314)
        self.assertAlmostEqual(sites['Shackleton']['lat'], -89.67, places=2)
        origin = dict(lat=0, lon=179)
        self.assertGreater(project(dict(lat=0, lon=-179), origin)[0], 0)
        self.assertAlmostEqual(project(dict(lat=90, lon=0), origin)[1], 1)
        self.assertLess(project(dict(lat=0, lon=0), origin)[2], 0)
        for site in sites.values():
            self.assertAlmostEqual(project(site, site)[2], 1)

    def test_sizes(self):
        for size in (0, -1, 1025, 2**32+1):
            with self.assertRaises(ValueError):
                Renderer(size, 120)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'bad.gray'
            for size in (524287, 524289):
                path.write_bytes(bytes(size))
                with self.assertRaises(ValueError):
                    texture(path)

    def test_carousel_and_vector_transport(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder)/"wp.json"), handheld=True)
            try:
                h = ui.handheld
                h.go(Screen.HOME)
                ui.render(TFTDisplay(handheld=True))
                h.shift_carousel(-2)
                self.assertEqual(h.carousel_idx, len(h._carousel_apps(ui))-2)
                ui.handle_action(Action.SELECT)
                self.assertEqual(h.overlay, "exploration")
                h.activate("atlas")
                self.assertEqual(ui.current_screen, Screen.ATLAS)
                encoder = IncrementalEncoder()
                packets = encoder.frame(ui)
                self.assertLessEqual(len(packets), 130)
                self.assertTrue(all(p.isascii() and len(p)<=639 for p in packets))
                encoder.acknowledge(1)
                ui.handle_action(Action.RIGHT)
                self.assertNotEqual(h.atlas_lon, catalogue()[0]["lon"])
                ui.handle_action(Action.ENC_CW)
                self.assertGreater(h.atlas_zoom, 0.58)
                ui.handle_action(Action.ENC_PRESS)
                self.assertEqual(h.page, 2)
                ui.render(TFTDisplay(handheld=True))
                ui.handle_action(Action.SELECT)
                self.assertEqual(h.page, 1)
                h.activate(("atlas_pick", len(catalogue()) - 1))
                self.assertEqual(h.atlas_index, len(catalogue()) - 1)
                self.assertEqual(h.page, 0)
                self.assertTrue(encoder.frame(ui))
                ui.handle_action(Action.BACK)
                self.assertEqual(ui.current_screen, Screen.HOME)
                self.assertFalse(h.atlas_sites)
                h.shift_carousel(2)
                self.assertEqual(h.carousel_idx, 0)
            finally:
                ui.close()

    def test_timeout_then_new_record(self):
        with patch.object(BridgeLink, "_worker"):
            link = BridgeLink()
        self.addCleanup(link.close)
        rpc = Mock()
        with self.assertRaises(ValueError):
            link._transmit_records(rpc, ["A"*640])
        rpc.call.side_effect = [TimeoutError()]*3 + ['OK','OK']
        with self.assertRaises(RuntimeError):
            link._transmit_records(rpc, ["fragment"])
        link._transmit_records(rpc, ["A"*81])
        self.assertEqual(rpc.call.call_args_list[-2].args, ('sx_part',0,2,'A'*80))
        self.assertEqual(rpc.call.call_args.args, ('sx_part',1,2,'A'))

    @unittest.skipUnless(os.getenv("EXO_TEST_GL") or (ROOT/"exo_render/libexo_gl.so").exists(),
                         "build libexo_gl first")
    def test_native(self):
        for _ in range(5):
            with Renderer(library=os.getenv("EXO_TEST_GL")) as renderer:
                with self.assertRaisesRegex(RuntimeError, "already active"):
                    Renderer(library=os.getenv("EXO_TEST_GL"))
                first, timing = renderer.render()
                self.assertEqual(len(first),38400)
                self.assertGreater(len(set(first)),40)
                self.assertGreater(timing.draw_ms,0)
                self.assertNotEqual(first,renderer.render(90)[0])
                self.assertEqual(first,renderer.render()[0])
                with self.assertRaises(RuntimeError):
                    renderer.render(latitude=91)
                self.assertEqual(first,renderer.render()[0])
            renderer.close()
            with self.assertRaises(RuntimeError):
                renderer.render()

    @unittest.skipUnless(os.getenv("EXO_TEST_GL") or (ROOT/"exo_render/libexo_gl.so").exists(),
                         "build libexo_gl first")
    def test_native_orientation(self):
        # A synthetic NE quadrant must appear in the upper right of the readback.
        raster = (bytes(512) + bytes([220])*512)*256 + bytes(1024*256)
        with patch("exo_render.texture", return_value=raster):
            with Renderer(library=os.getenv("EXO_TEST_GL")) as renderer:
                renderer.render(sun_east=0)
                pixels = renderer.buffer
                self.assertGreater(pixels[38*160+102], 0)
                for x,y in ((58,38),(58,82),(102,82)):
                    self.assertEqual(pixels[y*160+x], 0)
                renderer.render(east=180, sun_east=180)
                self.assertGreater(pixels[38*160+58], 0)
                self.assertEqual(pixels[38*160+102], 0)
