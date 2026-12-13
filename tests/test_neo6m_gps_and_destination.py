"""Focused regressions for standalone NEO-6M GPS integration and destination selection without origin."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import navigation as nav
from app import Screen, SURVIVEXApp
from sensor_sources import SensorSources
from test_stage6 import MockRouter, sentence, wait_for
from unoq_bridge import BridgeLink
from wokwi.display_adapter import IncrementalEncoder, TFTDisplay


class Neo6mGpsAndDestinationTests(unittest.TestCase):
    def _make_app(self, folder: str, wall, mono):
        sources = SensorSources(clock=lambda: wall[0], monotonic=lambda: mono[0])
        ui = SURVIVEXApp(
            storage_path=str(Path(folder) / "waypoints.json"),
            live_sensors=sources,
            live_start=True,
            live_declination=-1.2,
            handheld=True,
            pin_path=str(Path(folder) / "pin.json"),
            clean_mission=True,
        )
        ui.sensor_mode = nav.SensorMode.LIVE_GNSS
        return ui, sources

    def test_select_and_save_destination_without_origin_then_auto_guide_on_physical_fix(self):
        with TemporaryDirectory() as folder:
            wall = [1_700_000_000.0]
            mono = [100.0]
            with patch("exo_position.time.time", side_effect=lambda: wall[0]):
                ui, sources = self._make_app(folder, wall, mono)
                try:
                    # 1. With no origin fix and no target, Radar distinguishes missing destination.
                    snap0 = ui.radar.snapshot("Electronic City")
                    self.assertIsNone(snap0["position"])
                    self.assertFalse(snap0["guidance_allowed"])
                    self.assertIsNone(snap0["target"])
                    self.assertTrue(snap0["results"])
                    self.assertEqual(snap0["results"][0]["kind"], "no_origin")
                    self.assertNotIn("Supply a position", snap0["results"][0]["message"])

                    # 2. Cross-body Moon landmarks stay blocked while Earth origin is missing.
                    moon_snap = ui.radar.snapshot("Shackleton")
                    self.assertEqual(moon_snap["results"][0]["kind"], "cross-body")
                    with self.assertRaises(ValueError):
                        ui.radar.change("target", moon_snap["results"][0])
                    with self.assertRaises(ValueError):
                        ui.radar.change("here", {})

                    # 3. Search and select destination on LCD without origin -> succeeds immediately.
                    ui.handheld.go(Screen.LUNAR_NAV)
                    ui.handheld.exo_results = snap0["results"]
                    ui.handheld.radar_search_results = True
                    ui.handheld.page = 1
                    ui.handheld.activate(("exo_r_result", snap0["results"][0]))
                    self.assertEqual(ui.handheld.page, 0)

                    # Saved target & awaiting_origin distinction on HUD.
                    disp = TFTDisplay(handheld=True)
                    ui.render(disp)
                    texts = " | ".join(op[5] for op in disp.ops if op[0] == "t")
                    self.assertIn("Electronic City", texts)
                    self.assertIn("GPS Unavailable", texts)
                    self.assertIn("Target saved", texts)

                    # Location details page exposes Set destination & Set as base when origin absent.
                    ui.handheld.radar_detail = snap0["results"][0]
                    ui.handheld.page = 2
                    ui.render(disp)
                    cmds = [t[-1][0] if isinstance(t[-1], tuple) else t[-1] for t in ui.handheld.targets]
                    self.assertIn("exo_r_target", cmds)
                    self.assertIn("exo_r_base", cmds)

                    # 4. Feed valid physical NMEA GGA near Bengaluru (~14 km north of Electronic City).
                    wall[0] += 1.0
                    mono[0] += 1.0
                    # 12 deg 58.296' N = 12.9716, 77 deg 35.676' E = 77.5946
                    gga = sentence("GNGGA,120001,1258.2960,N,07735.6760,E,1,08,0.9,920.0,M,-85.0,M,,")
                    sources.physical.feed_nmea(gga)

                    snap1 = ui.radar.snapshot()
                    self.assertTrue(snap1["guidance_allowed"])
                    self.assertEqual(snap1["validity"], "available")
                    self.assertIn("Physical GPS", snap1["status"])
                    self.assertIsNotNone(snap1["guidance"])
                    self.assertGreater(snap1["guidance"]["distance_m"], 1000.0)
                    self.assertLess(snap1["guidance"]["distance_m"], 25000.0)
                    self.assertIsNotNone(snap1["guidance"]["bearing_deg"])
                finally:
                    ui.close()

    def test_physical_priority_over_mobile_tcp_and_source_switch_continuity(self):
        with TemporaryDirectory() as folder:
            wall = [1_700_000_000.0]
            mono = [100.0]
            with patch("exo_position.time.time", side_effect=lambda: wall[0]):
                ui, sources = self._make_app(folder, wall, mono)
                try:
                    # 1. With optional physical NEO-6M first when wireless absent
                    phys_gga = sentence("GPGGA,120001,1258.2960,N,07735.6760,E,1,09,0.8,920.0,M,-85.0,M,,")
                    sources.physical.feed_nmea(phys_gga)
                    r_phys = ui.position_report()
                    self.assertEqual(sources.selected, "physical")
                    self.assertTrue(r_phys.guidance_allowed)
                    self.assertAlmostEqual(r_phys.current_position["lat"], 12.9716, places=4)
                    self.assertEqual(ui.active_gps_source_label(), "Physical GPS (NEO-6M)")
                    self.assertEqual(r_phys.source_detail, "Physical GPS (NEO-6M)")

                    # 2. Mobile TCP 8888 takes mobile-first priority ~25 km away in Chandapura area.
                    # Must take priority AND not be rejected as a jump across provider switch.
                    wall[0] += 1.0
                    mono[0] += 1.0
                    mobile_gga = sentence("GPGGA,120002,1248.0000,N,07742.0000,E,1,07,1.2,900.0,M,-85.0,M,,")
                    sources.wireless.feed_nmea(mobile_gga)
                    r_mob = ui.position_report()
                    self.assertTrue(r_mob.guidance_allowed)
                    self.assertEqual(sources.selected, "wireless")
                    self.assertEqual(ui.active_gps_source_label(), "Mobile GNSS (Phone)")
                    self.assertEqual(r_mob.source_detail, "Mobile GNSS (Phone)")
                    self.assertEqual(r_mob.source, "PHONE_GNSS")

                    # 3. Invalid / corrupt NMEA sentences never fabricate physical fix
                    sources.physical.feed_nmea(b"$GPGGA,120003,1258.2960,N,07735.6760,E,0,02,9.9,920.0,M,-85.0,M,,*00\r\n")
                    wall[0] += 3.5
                    mono[0] += 3.5
                    mobile_gga2 = sentence("GPGGA,120006,1248.0010,N,07742.0010,E,1,07,1.2,900.0,M,-85.0,M,,")
                    sources.wireless.feed_nmea(mobile_gga2)
                    r_fb = ui.position_report()
                    self.assertEqual(sources.selected, "wireless")
                    self.assertTrue(r_fb.guidance_allowed)
                finally:
                    ui.close()

    def test_bridge_gga_ingestion_and_gps_diag_rendering(self):
        with TemporaryDirectory() as folder:
            wall = [1_700_000_000.0]
            mono = [100.0]
            with patch("exo_position.time.time", side_effect=lambda: wall[0]):
                ui, sources = self._make_app(folder, wall, mono)
                router = MockRouter()
                link = BridgeLink(bridge_factory=lambda: router, clock=lambda: mono[0])
                try:
                    wait_for(link, ui, lambda: link.active and link.confirmed)
                    raw_gga = sentence("GNGGA,120010,1258.2960,N,07735.6760,E,1,08,0.9,920.0,M,-85.0,M,,").decode("ascii").strip()
                    router.emit("gps", link.encoder.session, 0, raw_gga)
                    wait_for(link, ui, lambda: sources.gps().has_fix)
                    self.assertTrue(sources.gps().has_fix)
                    self.assertEqual(sources.selected, "physical")

                    # Classic Navigation also saves & renders destination without origin, then auto-guides
                    wp = ui.waypoint_mgr.add_waypoint("Originless Test", 12.8452, 77.6602, activate=True)
                    ui.handheld.go(Screen.NAVIGATION)
                    disp = TFTDisplay(handheld=True)
                    ui.render(disp)
                    nav_texts = " | ".join(op[5] for op in disp.ops if op[0] == "t")
                    self.assertIn("GPS Available", nav_texts)
                    self.assertEqual(ui.active_gps_source_label(), "Physical GPS (NEO-6M)")
                    self.assertIn(wp.display_name, nav_texts)
                    self.assertIn("km", nav_texts)

                    # Verify updated GPS Diagnostics screen displays PB7/PB6, edges, AFRL and raw hex
                    ui.last_gps_diag = {
                        "state": "NO_DEVICE_DATA",
                        "bytes": 0,
                        "sentences": 0,
                        "bad_sentences": 0,
                        "sats": 0,
                        "age_ms": 999999,
                        "baud": 9600,
                        "fe": 0,
                        "ore": 0,
                        "pb7": 1,
                        "pb6": 1,
                        "pb7_edges": 0,
                        "afrl": "77000000",
                        "isr": "006000d0",
                        "rx_hex": "",
                    }
                    ui.handheld.go(Screen.STATUS)
                    ui.handheld.page = 14
                    ui.render(disp)
                    texts = " | ".join(op[5] for op in disp.ops if op[0] == "t")
                    self.assertIn("PB7:1 PB6:1 Edges:0 AF:77000000", texts)
                finally:
                    link.close()
                    ui.close()


if __name__ == "__main__":
    unittest.main()
