import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import Action, Screen, SURVIVEXApp
from exo_odyssey import Descent
from exo_render import Renderer
from exo_render.lunar_terrain import height, pack, slope
from wokwi.display_adapter import IncrementalEncoder


class FlightTests(unittest.TestCase):
    def test_lunar_mesh_matches_contact_samples(self):
        self.assertEqual(len(pack()),129*129*4)
        for x in (-12,0,12):
            self.assertEqual(height(x),0)
            self.assertEqual(slope(x),0)
        x = max(range(36,105),key=lambda candidate: height(candidate))
        self.assertGreater(height(x),0)
        sim=Descent()
        sim.toggle()
        sim.x,sim.altitude,sim.vx,sim.vy = x,height(x)+.018,0,-2
        sim.step()
        self.assertEqual(sim.status,"CRASH")
        self.assertEqual(sim.clearance,0)
        self.assertEqual(sim.failure,"Outside marked landing zone")

    def test_contact_slope_and_throttle(self):
        from unittest.mock import patch
        sim=Descent()
        sim.toggle()
        sim.altitude,sim.vy,sim.throttle = .02,-2,55
        self.assertEqual(sim.flight_view()[4],.55)
        with patch("exo_odyssey.slope",return_value=.30):
            sim.step()
        self.assertEqual(sim.failure,"Unsafe landing attitude or slope")
        self.assertEqual(sim.flight_view()[4],0)
        sim.restart()
        self.assertEqual(sim.status,"READY")
        self.assertEqual(sim.throttle,0)
        sim.toggle()
        sim.toggle()
        before=sim.flight_view()
        self.assertFalse(sim.update(1000))
        self.assertEqual(sim.flight_view(),before)

    def test_viewport_handoff_and_camera(self):
        with TemporaryDirectory() as folder:
            ui= SURVIVEXApp(storage_path=str(Path(folder)/"wp.json"),handheld=True)
            try:
                h=ui.handheld
                enc=IncrementalEncoder()
                enc.spi3_enabled = True
                h.atlas_gpu_active = True
                h.go(Screen.ATLAS)
                enc.frame(ui)
                enc.acknowledge(1)
                old=enc.atlas_token
                h.go(Screen.ODYSSEY)
                h.activate("descent_toggle")
                begin=json.loads(enc.frame(ui)[0])["body"]
                self.assertEqual((begin["screen"],begin["mode"]),("ATLAS","FULL"))
                enc.acknowledge(2)
                self.assertEqual(enc.viewport_owner,"ODYSSEY")
                self.assertNotEqual(enc.atlas_token,old)
                flight_token=enc.atlas_token
                ui.handle_action(Action.UP)
                self.assertTrue(h.descent.cockpit)
                ui.handle_action(Action.UP)
                self.assertTrue(h.descent.cockpit)
                begin=json.loads(enc.frame(ui)[0])["body"]
                self.assertEqual(begin["mode"],"DELTA")
                enc.acknowledge(3)
                self.assertEqual(enc.atlas_token,flight_token)
                ui.handle_action(Action.ENC_PRESS)
                begin=json.loads(enc.frame(ui)[0])["body"]
                self.assertNotEqual(begin["screen"],"ATLAS")
                enc.acknowledge(4)
                self.assertIsNone(enc.viewport_owner)
                self.assertEqual(enc.atlas_token,0)
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen,Screen.HOME)
            finally:
                ui.close()

    def test_hud_pending_preserves_latest_flight_state(self):
        from exo_render.atlas_stream import AtlasStream
        from types import SimpleNamespace as State
        import threading

        with TemporaryDirectory() as folder:
            ui=SURVIVEXApp(storage_path=str(Path(folder)/"wp.json"),handheld=True)
            try:
                h=ui.handheld
                h.go(Screen.ODYSSEY)
                h.atlas_gpu_active=True
                h.activate("descent_toggle")
                # Inspect publication independently of device I/O.
                stream=object.__new__(AtlasStream)
                stream.view=None
                stream.adaptive=False
                stream.condition=threading.Condition()
                stream._present_wake=threading.Event()
                enc=State(pending=None,viewport_owner="ODYSSEY",baseline=("ATLAS",[]),atlas_token=901)
                stream.update(ui,enc,True)
                original=stream.view
                enc.pending=(12,"ATLAS",[])
                h.descent.step()
                stream.update(ui,enc,True)
                self.assertEqual(stream.view[0],901)
                self.assertNotEqual(stream.view,original)
                h.activate("descent_menu")
                stream.update(ui,enc,True)
                self.assertIsNone(stream.view)
            finally:
                ui.close()

    @unittest.skipUnless(os.getenv("EXO_TEST_GL"),"requires compiled EGL renderer")
    def test_perspective_cameras_and_exhaust(self):
        with Renderer(library=os.getenv("EXO_TEST_GL"),body="odyssey") as render:
            state=(4,15,-1,11,.67,24,0)
            chase,_=render.render_flight(state)
            no_exhaust,_=render.render_flight(state[:4]+(0,)+state[5:])
            cockpit,_=render.render_flight(state[:-1]+(1,))
            moved,_=render.render_flight((8,12)+state[2:])
            reduced,_=render.render_flight(state,size=(120,90))
            self.assertGreater(len(set(chase)),40)
            self.assertEqual(len({chase,no_exhaust,cockpit,moved}),4)
            self.assertEqual(len(reduced),21600)
            self.assertEqual(render.render_flight(state)[0],chase)
            with self.assertRaises(RuntimeError):
                render.render_flight((float("nan"),)+state[1:])
        with Renderer(library=os.getenv("EXO_TEST_GL")) as atlas:
            self.assertGreater(len(set(atlas.render()[0])),40)
