"""End-to-end handheld checks. EXO_RADAR_WORLD points to an indexed GeoNames DB."""
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from app import SURVIVEXApp, Screen, Action
from exo_radar import marker_offset, earth_dots
from exo_radar_panel import CYAN, YELLOW
from hardware_sensors import LiveSensors
from navigation import GPSReading, SensorMode, WaypointManager
from wokwi.display_adapter import TFTDisplay, IncrementalEncoder, bounds, rgb565

WORLD = Path(os.getenv("EXO_RADAR_WORLD", "places_world.db")).absolute()
REGIONAL = Path("places_bengaluru.db").absolute()


class InteractiveRadar(unittest.TestCase):
    def start(self, lat=12.9716, lon=77.5946, worker=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"wp.json"
        now = time.time()
        sensor = LiveSensors(clock=lambda: now)
        sensor._gps = GPSReading(lat,lon,accuracy_m=6,timestamp=now,sensor_mode=SensorMode.LIVE_GNSS)
        sensor.compass_sample(43,True,now)
        self.ui = SURVIVEXApp(storage_path=str(self.path),db_path=str(REGIONAL),handheld=True,
            live_sensors=sensor,clean_mission=True,live_start=True,global_db=WORLD,async_search=worker)
        self.addCleanup(self.ui.close)
        self.ui.unlocked = True
        self.h = self.ui.handheld
        self.h.go(Screen.LUNAR_NAV)
        self.r = self.ui.radar
        self.r.change("range",dict(value=5000))
        self.frame()

    def frame(self, action=None):
        if action is not None:
            self.ui.handle_action(action)
        d = TFTDisplay(handheld=True)
        self.ui.render(d)
        for op in d.ops:
            x,y,r,b = bounds(op)
            self.assertTrue(x>=0 and y>=0 and r<=320 and b<=240,op)
        self.ops = d.ops
        return " ".join(o[-1] for o in d.ops if o[0]=="t")

    def choose(self, command):
        for _ in range(len(self.h.targets)):
            key = self.h.targets[self.h.focus][-1]
            if (key[0] if isinstance(key,tuple) else key)==command:
                return self.frame(Action.SELECT)
            self.frame(Action.ENC_CW)
        self.fail(str(self.h.targets))

    def records(self, dots):
        self.assertGreater(len(dots),0)
        self.assertLessEqual(len(dots),12)
        offsets = []
        for p in dots:
            db,table = (WORLD,"location") if p["source"]=="GeoNames" else (REGIONAL,"places")
            with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as conn:
                row = conn.execute(f"select name,lat,lon from {table} where id=?",(p["place_id"],)).fetchone()
            self.assertEqual(row,(p["name"],p["lat"],p["lon"]))
            x,y = marker_offset(p,5000)
            offsets.append((x,y))
            self.assertTrue(any(op[:6]==["r",89+x,113+y,5,5,65535] for op in self.ops))
        for (x,y),(a,b) in combinations(offsets,2):
            self.assertGreaterEqual((x-a)**2+(y-b)**2,196)

    def test_regional_controls(self):
        self.start()
        dots = self.r.snapshot()["nearby"]
        self.records(dots)
        self.assertTrue(any(p["category"] in ("hospital","clinic","police") for p in dots))
        self.frame(Action.RIGHT)
        self.assertIn("SELECTED",self.frame(Action.RIGHT))
        self.assertTrue(any(o[0]=="r" and o[5]==rgb565(CYAN) for o in self.ops))
        spot = self.h.targets[self.h.focus][-1]
        self.assertEqual(len(spot[1]),1)
        item = spot[1][0]
        info = self.frame(Action.SELECT)
        for label in ("Navigate","Save waypoint","deg",item["name"][:6]):
            self.assertIn(label,info)
        self.frame(Action.ENC_PRESS)
        self.assertEqual(self.h.targets[self.h.focus][-1],spot)
        self.assertEqual(self.r.snapshot()["range"],5000)
        self.frame(Action.UP)
        zoom = self.r.snapshot()
        self.assertEqual(zoom["range"],2000)
        self.assertTrue(all(p["distance_m"]<=2000 for p in zoom["nearby"]))
        self.assertTrue(any(p["distance_m"]>2000 for p in dots))
        self.frame(Action.DOWN)
        self.assertLessEqual(len(IncrementalEncoder().frame(self.ui)),130)

    @unittest.skipUnless(WORLD.with_suffix(".grid").is_file(),"requires indexed GeoNames")
    def test_global_worker_and_persistence(self):
        self.start(35.68,139.69,True)
        if self.r._dot_job:
            self.r._dot_job[1].result(timeout=10)
        self.frame()
        dots = self.r.snapshot()["nearby"]
        self.records(dots)
        self.assertTrue(all(p["source"]=="GeoNames" for p in dots))
        self.choose("exo_r_spot")
        item = self.h.radar_detail
        self.choose("exo_r_save")
        if self.h.write:
            self.h.write[0].result(timeout=5)
            self.h.poll_write()
        saved = WaypointManager(str(self.path))
        wp = saved.get_waypoint(item["name"])
        self.assertEqual((wp.lat,wp.lon),(item["lat"],item["lon"]))
        self.assertIsNone(saved.active_waypoint_name)
        self.choose("exo_r_navigate")
        target = self.r.snapshot()["target"]
        self.assertEqual((target["lat"],target["lon"]),(wp.lat,wp.lon))
        self.assertTrue(any(o[0]=="l" and o[-1]==rgb565(YELLOW) for o in self.ops))
        self.h.go(Screen.NAVIGATION)
        self.assertIn(item["name"][:6],self.frame())
        self.assertTrue(any(p["source"]=="GeoNames" for p in self.r.search("Tokyo",None)))

    def test_filters_integrity_and_space(self):
        self.start()
        self.h.activate(("exo_page",5))
        self.frame()
        self.h.activate(("exo_r_near_cat","hospital"))
        self.frame()
        self.choose("exo_r_plot")
        hospitals = self.r.snapshot()["nearby"]
        self.assertTrue(hospitals and all(p["category"]=="hospital" for p in hospitals))
        pos = self.r.snapshot()["position"]
        with patch.object(self.r,"origin",return_value=(pos,"Last fix",False)):
            self.assertFalse(self.r.snapshot()["nearby"])
            self.frame()
            self.assertFalse(any(t[-1][0]=="exo_r_spot" for t in self.h.targets))
        with patch.object(self.r,"origin",return_value=(None,"No fix",False)):
            self.assertFalse(self.r.snapshot()["nearby"])
        self.r.change("env",{"value":"SPACE"})
        self.h.activate("exo_r_demo_moon")
        self.frame()
        self.assertTrue(all(p["body"]=="Moon" for p in self.r.snapshot()["nearby"]))

    def test_reprojection_and_duplicate(self):
        self.start()
        s = self.r.snapshot()
        p = s["nearby"][0]
        other = dict(p,source="second catalog")
        self.assertEqual(len(earth_dots(s["position"],[p,other],5000)),1)
        moved = dict(s["position"],lat=s["position"]["lat"]+.0001)
        self.assertNotEqual(earth_dots(moved,[p],5000),[p])
