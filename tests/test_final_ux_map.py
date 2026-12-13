import math
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import Screen, SURVIVEXApp
from exo_lunar_map import H, W, coordinates, pan, project, viewport
from exo_systems import landmarks
from wokwi.display_adapter import IncrementalEncoder, TFTDisplay


class LunarMapTests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ui=SURVIVEXApp(storage_path=str(Path(folder.name)/"waypoints.json"),handheld=True)
        self.addCleanup(self.ui.close)
        self.panel=self.ui.handheld
        self.panel.go(Screen.LUNAR_NAV)

    def test_projection_and_poles(self):
        self.assertTrue((Path(__file__).resolve().parents[1]/"mission_control/lunar-albedo.jpg").is_file())
        self.assertEqual(project((0,0,1),0,0),(W/2,H/2))
        from exo_geodesy import surface_distance_m
        for v in (viewport(-90,179,1), viewport(70,179,1), viewport(0,0,1)):
            lat,lon=coordinates(v,W/2+28,H/2)
            self.assertAlmostEqual(surface_distance_m(*v[:2],lat,lon),28000,places=4)
            x,y=project(v,lat,lon)
            self.assertAlmostEqual(x,W/2+28)
            self.assertAlmostEqual(y,H/2)
        shackleton=landmarks("Shackleton")[0]
        self.assertAlmostEqual(shackleton["lat"],-89.67,delta=.15)
        self.assertAlmostEqual(shackleton["lon"],129,delta=2)

    def test_radar_controls_and_stable_complete_frame(self):
        self.ui.radar.change("demo",{})
        enc=IncrementalEncoder()
        packets=enc.frame(self.ui)
        self.assertLessEqual(len(packets)-2,128)
        self.assertTrue(enc.acknowledge(1))
        self.assertIsNone(enc.frame(self.ui))
        self.panel.activate(("exo_r_zoom",-1))
        self.assertEqual(self.ui.radar.snapshot()["range"],500)
        self.ui.render(TFTDisplay(handheld=True))
        spots=[t for t in self.panel.targets if isinstance(t[-1],tuple) and t[-1][0]=="exo_r_spot"]
        self.assertTrue(spots)
        self.assertTrue(all(t[2]>=23 and t[3]>=23 for t in spots))
        self.panel.activate(spots[0][-1])
        if self.panel.page==1:
            self.panel.activate(("exo_r_result",self.panel.exo_results[0]))
        self.assertEqual(self.panel.page,2)
        self.panel.activate(("exo_r_base",self.panel.radar_detail))
        self.panel.activate("exo_r_return")
        state=self.ui.radar.snapshot()
        self.assertEqual(state["target"]["name"],state["base"]["name"])
        self.assertEqual(state["target"]["body"],"Earth")
        self.panel.activate("exo_r_clear")
        self.assertIsNone(self.ui.radar.snapshot()["target"])

    def test_unified_search_and_body_boundary(self):
        radar=self.ui.radar
        radar.change("demo",{})
        for query,kind,page in (("Minto Eye","local",0),("Shackleton","cross-body",2)):
            self.panel.activate(("exo_edit","radar_search"))
            self.ui.render(TFTDisplay(handheld=True))
            self.ui.exo_input=query
            self.panel.activate("exo_submit")
            item=self.panel.exo_results[0]
            self.assertEqual(item["kind"],kind)
            self.panel.activate(("exo_r_result",item))
            self.assertEqual(self.panel.page,page)
        self.assertIn("384,400",item["message"])
        self.assertNotIn("bearing_deg",item)
        self.assertTrue(all(p["body"]=="Earth" for p in radar.snapshot()["nearby"]))
        self.assertEqual(radar.snapshot()["target"]["name"],"Minto Eye Hospital")
        radar.change("position",dict(body="Earth",lat=40,lon=30))
        self.assertEqual(radar.snapshot("Minto Eye")["results"][0]["kind"],"distant")
        radar.change("position",dict(body="Moon",source="Simulated",lat=item["lat"],lon=item["lon"]))
        self.assertEqual(radar.snapshot("Shackleton")["results"][0]["kind"],"local")

    def test_motion_filter_and_ring_scale(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from navigation import GPSReading,SensorMode
        from exo_radar_panel import marker,CX,CY,R
        radar=self.ui.radar
        radar.ui = SimpleNamespace()  # exercise the standalone sensor interpolation path
        gps=GPSReading(12,77,timestamp=100,accuracy_m=8,sensor_mode=SensorMode.LIVE_GNSS)
        sensors=SimpleNamespace(gps=gps,has_position=True)
        with patch("exo_radar.time.monotonic",return_value=0):
            first, _, _ = radar.origin({}, sensors)
            gps.lat+=.00001
            gps.timestamp+=1
            self.assertEqual(radar.origin({},sensors)[0]["lat"],first["lat"])
            gps.lat+=.001
            gps.timestamp+=1
            self.assertEqual(radar.origin({},sensors)[0]["lat"],first["lat"])
        with patch("exo_radar.time.monotonic",return_value=.3):
            self.assertTrue(first["lat"]<radar.origin({},sensors)[0]["lat"]<gps.lat)
        with patch("exo_radar.time.monotonic",return_value=2):
            self.assertEqual(radar.origin({},sensors)[0]["lat"],gps.lat)
        sensors.has_position=False
        self.assertIn("Last fix",radar.origin({},sensors)[1])
        self.assertEqual(marker(dict(bearing_deg=90,distance_m=500),1000),(CX+R//2,CY))
        self.assertEqual(marker(dict(bearing_deg=0,distance_m=2000),1000),(CX,CY-R))

    def test_echo_primary_actions(self):
        self.panel.go(Screen.ECHO_LINK)
        self.ui.render(TFTDisplay(handheld=True))
        self.assertEqual([t[-1] for t in self.panel.targets],["back",("exo_page",2),("exo_page",8),("exo_page",6)])
