"""Mission dynamics, handheld routing and offline celestial assets."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import Action, Screen, SURVIVEXApp
from exo_atlas import choose, project, zoom_level
from exo_odyssey import Descent, GRAVITY, STEP
from exo_planets import BODIES
from exo_render import Renderer
from wokwi.display_adapter import IncrementalEncoder, TFTDisplay


class HackathonTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ui = SURVIVEXApp(storage_path=str(Path(folder.name)/"wp.json"),handheld=True)
        self.addCleanup(self.ui.close)
        self.panel = self.ui.handheld

    def render(self):
        display = TFTDisplay(handheld=True)
        self.ui.render(display)
        return [op[5] for op in display.ops if op[0]=="t"]

    def test_catalogue_and_fallback(self):
        self.assertEqual(tuple(BODIES),("mercury","venus","earth","moon","mars","jupiter","saturn","uranus","neptune"))
        h = self.panel
        h.go(Screen.ATLAS)
        self.ui.handle_action(Action.ENC_PRESS)
        h.activate("atlas_selector")
        lines = self.render()
        for body in BODIES.values():
            self.assertTrue(any(body.name in line for line in lines))
            h.activate(("atlas_body",body.id))
            self.assertTrue(h.atlas_asset_ok)
            self.assertTrue(h.atlas_sites)
            h.activate("atlas_facts")
            self.assertTrue(any("Approx." in line for line in self.render()))
            h.activate("atlas_environment")
            if body.giant:
                self.assertTrue(any("No solid" in line for line in self.render()))
        with patch("exo_atlas.Path.stat",side_effect=FileNotFoundError):
            choose(h,"mars")
        self.assertFalse(h.atlas_asset_ok)
        h.page = 0
        h.atlas_gpu_active = True
        self.assertTrue(any("(Vector)" in line for line in self.render()))
        enc = IncrementalEncoder()
        enc.spi3_enabled = True
        enc.frame(self.ui)
        self.assertNotEqual(enc.pending[1],"ATLAS")
        self.ui.handle_action(Action.HOME)
        self.assertEqual(self.ui.current_screen,Screen.HOME)
        h.go(Screen.ATLAS)
        self.assertEqual(h.atlas_body,"mars")

    def test_projection_and_zoom(self):
        origin = dict(lat=0,lon=0)
        self.assertGreater(project(dict(lat=0,lon=70),origin)[2],0)
        self.assertLess(project(dict(lat=0,lon=110),origin)[2],0)
        self.assertEqual([zoom_level(z) for z in (.58,.9,1.6)],["far","medium","near"])

    def test_odyssey_controls_and_transport(self):
        h = self.panel
        h.go(Screen.ODYSSEY)
        self.assertTrue(any("LUNAR DESCENT" in line for line in self.render()))
        self.ui.handle_action(Action.SELECT)
        self.assertEqual(h.descent.status,"DESCENT")
        self.ui.handle_action(Action.ENC_CW)
        self.ui.handle_action(Action.RIGHT)
        self.assertEqual((h.descent.throttle,h.descent.angle),(5,5))
        enc = IncrementalEncoder()
        self.assertTrue(enc.frame(self.ui))
        self.ui.handle_action(Action.ENC_PRESS)
        self.assertEqual((h.page,h.descent.status),(1,"PAUSED"))
        self.ui.handle_action(Action.HOME)
        self.assertEqual(self.ui.current_screen,Screen.HOME)
        self.render()
        self.ui.handle_action(Action.SELECT)
        self.assertEqual(self.ui.current_screen,Screen.CONTINGENCY)

    def test_physics_and_pause(self):
        sim = Descent()
        sim.toggle()
        start = sim.vy
        sim.step()
        self.assertAlmostEqual(sim.vy,start-GRAVITY*STEP)
        fuel = sim.fuel
        sim.throttle = 100
        start = sim.vy
        sim.step()
        self.assertGreater(sim.vy,start)
        self.assertLess(sim.fuel,fuel)
        sim.fuel = 0
        start = sim.vy
        sim.step()
        self.assertAlmostEqual(sim.vy,start-GRAVITY*STEP)
        sim.update(0)
        sim.update(100)
        self.assertLessEqual(sim.seconds,.26)
        sim.toggle()
        elapsed = sim.steps
        sim.update(500)
        sim.toggle()
        sim.update(1000)
        self.assertEqual(sim.steps,elapsed)
        sim.restart()
        self.assertEqual(sim.steps,0)

    def test_achievable_training_and_determinism(self):
        scores = []
        for _ in range(2):
            sim = Descent()
            sim.toggle()
            for _ in range(1600):
                sim.throttle = 45 if sim.altitude<8 and sim.vy<-1.7 else 25
                sim.step()
            self.assertEqual(sim.status,"LANDED")
            scores.append(sim.score())
        self.assertEqual(*scores)
        self.assertGreater(scores[0],400)
        harder = Descent(2)
        self.assertGreater(harder.altitude,sim.preset.altitude)
        harder.toggle()
        for _ in range(1600):
            harder.step()
        self.assertEqual((harder.status,harder.score()),("CRASH",0))

    @unittest.skipUnless(os.getenv("EXO_TEST_GL"),"requires compiled EGL renderer")
    def test_all_native_textures(self):
        frames = set()
        for body in BODIES:
            with Renderer(library=os.getenv("EXO_TEST_GL"),body=body) as renderer:
                frame,_ = renderer.render(size=(120,90))
                self.assertEqual(len(frame),21600)
                frames.add(frame)
        self.assertEqual(len(frames),9)
