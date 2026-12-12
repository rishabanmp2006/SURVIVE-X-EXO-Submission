"""Regressions for non-GNSS mobile fused-location fallback and source separation."""
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

import navigation as nav
from app import Screen, SURVIVEXApp
from exo_position import PositionState
from sensor_sources import SensorSources
from test_wireless_gnss import sentence
from wireless_gnss import DEFAULT_TOKEN, WirelessGNSSReceiver
from wokwi.display_adapter import TFTDisplay


class MobileFusedFallbackTests(unittest.TestCase):
    def test_fused_fallback_validation_labeling_priority_and_no_fabrication(self):
        with TemporaryDirectory() as folder:
            wall = [1_700_000_000.0]
            mono = [100.0]
            sources = SensorSources(clock=lambda: wall[0], monotonic=lambda: mono[0])
            recv = WirelessGNSSReceiver(
                sources.wireless,
                port=0,
                token=DEFAULT_TOKEN,
                freshness_timeout=3.0,
                clock=lambda: wall[0],
                monotonic=lambda: mono[0],
            )
            with patch("exo_position.time.time", side_effect=lambda: wall[0]):
                ui = SURVIVEXApp(
                    storage_path=str(Path(folder) / "wp.json"),
                    live_sensors=sources,
                    live_start=True,
                    live_declination=-1.07,
                    handheld=True,
                    pin_path=str(Path(folder) / "pin.json"),
                    clean_mission=True,
                )
                try:
                    ui.sensor_mode = nav.SensorMode.LIVE_GNSS
                    dest = ui.radar.search("Beguru", None)[0]
                    ui.radar.change("target", dest)

                    # 1. Strictly reject fused packets missing genuine accuracy or exceeding 30m limit
                    self.assertFalse(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 13.13438, "lon": 77.56820, "time": wall[0], "provider": "fused"})}'
                    ))
                    self.assertEqual(sources.wireless.fused_reject_counts["missing_accuracy"], 1)
                    self.assertFalse(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 13.13438, "lon": 77.56820, "accuracy": 45.0, "time": wall[0], "provider": "fused"})}'
                    ))
                    self.assertEqual(sources.wireless.fused_reject_counts["poor_accuracy"], 1)
                    self.assertFalse(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 13.13438, "lon": 77.56820, "accuracy": 14.0, "time": wall[0], "mock": True})}'
                    ))
                    self.assertFalse(sources.gps().has_fix)

                    # 2. Valid indoor fused location (e.g. Wi-Fi/network 14.2m accuracy) accepted cleanly
                    self.assertTrue(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 12.9716, "lon": 77.5946, "accuracy": 14.2, "time": wall[0], "provider": "fused"})}'
                    ))
                    gps = sources.gps()
                    self.assertTrue(gps.has_fix)
                    self.assertEqual(sources.selected, "wireless_fused")
                    # Never fabricates GNSS satellite count, HDOP, or fix_quality
                    self.assertIsNone(gps.satellites)
                    self.assertIsNone(gps.hdop)
                    self.assertIsNone(gps.fix_quality)
                    self.assertEqual(gps.accuracy_m, 14.2)
                    self.assertEqual(ui.active_gps_source_label(), "Mobile Fused Location (Non-GNSS)")

                    # 3. Concurrent raw GNGGA fix quality 0 from modem MUST NOT wipe fused fallback
                    self.assertFalse(recv.process_incoming_line(
                        sentence("GNGGA,172500.00,,,,,0,00,,,M,,M,,").decode().strip()
                    ))
                    self.assertTrue(sources.gps().has_fix)
                    self.assertEqual(sources.selected, "wireless_fused")

                    # 4. Integrity engine accepts valid fused location without requiring sats/HDOP
                    rep = ui.position_report()
                    self.assertEqual(rep.state, PositionState.VALID)
                    self.assertEqual(rep.source_detail, "Mobile Fused Location (Non-GNSS)")
                    self.assertEqual(rep.provenance, "MOBILE_FUSED_FUSED")
                    self.assertTrue(rep.guidance_allowed)

                    # Radar computes distance & bearing to saved destination
                    snap = ui.radar.snapshot()
                    self.assertTrue(snap["guidance_allowed"])
                    self.assertIn("Mobile Fused", snap["status"])
                    self.assertIsNotNone(snap["target"]["distance_m"])
                    self.assertIsNotNone(snap["target"]["bearing_deg"])

                    # Handheld renders neutral Position Available & Acc/Age on normal screens (no PHONE_FUSED/MOBILE_FUSED jargon)
                    disp = TFTDisplay(handheld=True)
                    ui.handheld.go(Screen.NAVIGATION)
                    ui.render(disp)
                    texts = " | ".join(op[5] for op in disp.ops if op[0] == "t")
                    self.assertIn("Position Available", texts)
                    for jargon in ("PHONE_FUSED", "PHONE_GNSS", "MOBILE_FUSED", "wireless_fused", "LIVE GNSS", "QMC5883P"):
                        self.assertNotIn(jargon, texts)

                    ui.handheld.go(Screen.STATUS)
                    ui.handheld.page = 1
                    ui.render(disp)
                    detail_texts = " | ".join(op[5] for op in disp.ops if op[0] == "t")
                    self.assertIn("Satellites: N/A (Non-GNSS)  HDOP: N/A", detail_texts)
                    self.assertIn("GPS Accuracy: +/-14.2 m", detail_texts)

                    # 5. Movement plausibility jump check still rejects impossible teleport on fused
                    wall[0] += 1.0
                    mono[0] += 1.0
                    self.assertTrue(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 22.9716, "lon": 87.5946, "accuracy": 14.2, "time": wall[0], "provider": "fused"})}'
                    ))
                    rep_jump = ui.position_report()
                    self.assertEqual(rep_jump.state, PositionState.REJECTED)
                    self.assertFalse(rep_jump.guidance_allowed)

                    # 6. Mobile GNSS (NMEA) supersedes Fused immediately; optional Physical NEO-6M does not override Mobile
                    wall[0] += 1.0
                    mono[0] += 1.0
                    self.assertTrue(recv.process_incoming_line(
                        sentence("GPGGA,172502.00,1258.2960,N,07735.6760,E,1,11,2.5,821.2,M,-85.0,M,,").decode().strip()
                    ))
                    self.assertTrue(sources.gps().has_fix)
                    self.assertEqual(sources.selected, "wireless")
                    self.assertEqual(ui.position_report().state, PositionState.VALID)
                    self.assertEqual(ui.position_report().source, "PHONE_GNSS")

                    wall[0] += 1.0
                    mono[0] += 1.0
                    self.assertEqual(sources.physical.feed_nmea(
                        sentence("GNGGA,172503.00,1258.2970,N,07735.6770,E,1,09,0.9,920.0,M,-85.0,M,,")
                    ), 1)
                    self.assertTrue(sources.gps().has_fix)
                    self.assertEqual(sources.selected, "wireless")
                    self.assertEqual(ui.active_gps_source_label(), "Mobile GNSS (Phone)")

                    # 7. Fused staleness watchdog clears fused fix cleanly after >10s
                    recv.connected = True
                    wall[0] += 12.0
                    mono[0] += 12.0
                    recv.check_watchdog()
                    self.assertIsNone(sources.wireless.fused())
                    self.assertFalse(sources.gps().has_fix)
                    self.assertIsNone(sources.selected)
                finally:
                    ui.close()
                    recv.close()

    def test_fused_tcp_socket_streaming(self):
        sensors = SensorSources()
        receiver = WirelessGNSSReceiver(sensors.wireless)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        client = socket.create_connection(listener.getsockname())
        server, address = listener.accept()
        worker = threading.Thread(target=receiver._handle_connection, args=(server, address))
        worker.start()
        try:
            client.settimeout(2)
            client.sendall(f"AUTH {DEFAULT_TOKEN}\n".encode())
            self.assertEqual(client.recv(128), b"OK SURVIVEX_GNSS_READY\n")
            payload = json.dumps({"lat": 12.9716, "lon": 77.5946, "accuracy": 18.5, "time": time.time(), "provider": "fused"})
            client.sendall(f"#FUSED {payload}\n".encode())
            deadline = time.monotonic() + 2
            while not sensors.gps().has_fix and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(sensors.gps().has_fix)
            self.assertEqual(sensors.selected, "wireless_fused")
            self.assertIsNone(sensors.gps().satellites)
        finally:
            client.close()
            worker.join(2)
            receiver.close()
            listener.close()

    def test_ghost_unity_aegis_rtb_compass_absent_and_captured_sequence(self):
        from ghost_runtime import GhostRuntime
        with TemporaryDirectory() as folder:
            wall = [1_797_103_000.0]
            mono = [200.0]
            sources = SensorSources(clock=lambda: wall[0], monotonic=lambda: mono[0])
            recv = WirelessGNSSReceiver(
                sources.wireless,
                port=0,
                token=DEFAULT_TOKEN,
                freshness_timeout=3.0,
                clock=lambda: wall[0],
                monotonic=lambda: mono[0],
            )
            ghost = GhostRuntime(folder, clock=lambda: mono[0])
            with patch("exo_position.time.time", side_effect=lambda: wall[0]), \
                 patch("exo_radar.time.monotonic", side_effect=lambda: mono[0]), \
                 patch("app.time.time", side_effect=lambda: wall[0]):
                ui = SURVIVEXApp(
                    storage_path=str(Path(folder) / "wp.json"),
                    live_sensors=sources,
                    live_start=True,
                    live_declination=-1.07,
                    handheld=True,
                    ghost=ghost,
                    pin_path=str(Path(folder) / "pin.json"),
                    clean_mission=True,
                )
                try:
                    recv.connected = True
                    ui.sensor_mode = nav.SensorMode.LIVE_GNSS
                    dest = ui.radar.search("Beguru", None)[0]
                    ui.radar.change("target", dest)

                    # Interleaved captured formats + minor 0.15s NTP lead + 3.2m fused indoor accuracy + no compass
                    self.assertFalse(recv.process_incoming_line(
                        sentence("GNGGA,191500.00,,,,,0,00,,,M,,M,,").decode().strip()
                    ))
                    self.assertTrue(recv.process_incoming_line("#STATUS HEARTBEAT"))
                    self.assertTrue(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 12.9716, "lon": 77.5946, "accuracy": 3.2, "time": wall[0] + 0.15, "provider": "fused", "mock": False})}'
                    ))
                    ui.tick(wall[0])

                    nav_st = ui.navigation_state()
                    rep = ui.position_report()
                    rad = ui.radar.snapshot()
                    aeg = ui.aegis.evaluate()

                    # Authoritative source agreement across Navigation, Radar, AEGIS (even with Ghost attached)
                    self.assertTrue(nav_st.has_position)
                    self.assertTrue(rep.guidance_allowed)
                    self.assertTrue(rad["guidance_allowed"])
                    self.assertEqual(rep.source, "PHONE_FUSED")
                    self.assertEqual(rad["integrity"]["source"], "PHONE_FUSED")
                    self.assertIsNotNone(rad["integrity"]["timestamp"])
                    self.assertIn("PHONE_FUSED", aeg["capabilities"]["navigation"])
                    self.assertNotIn("LIVE GNSS", aeg["capabilities"]["navigation"])

                    # Compass unavailable -> heading None, yet geographic distance & bearing computed cleanly
                    self.assertIsNone(rad["heading"])
                    self.assertEqual(rad["reference"], "Heading unavailable")
                    self.assertIsNotNone(rad["target"]["distance_m"])
                    self.assertIsNotNone(rad["target"]["bearing_deg"])
                    sol = nav_st.to_destination(nav.Waypoint("Beguru", dest["lat"], dest["lon"]))
                    self.assertIsNotNone(sol.distance_m)
                    self.assertIsNotNone(sol.bearing_deg)
                    self.assertIsNone(sol.turn_angle_deg)

                    # Handheld Navigation, Radar, AEGIS, and Home show neutral terms with zero provider jargon
                    for scr, pg in (
                        (Screen.HOME, 0),
                        (Screen.NAVIGATION, 0),
                        (Screen.LUNAR_NAV, 0),
                        (Screen.CONTINGENCY, 0),
                        (Screen.CONTINGENCY, 2),
                        (Screen.STATUS, 8),
                    ):
                        d_scr = TFTDisplay(handheld=True)
                        ui.handheld.go(scr)
                        ui.handheld.page = pg
                        ui.render(d_scr)
                        scr_texts = " | ".join(op[5] for op in d_scr.ops if op[0] == "t" and op[5] != "?")
                        for jargon in ("PHONE_FUSED", "PHONE_GNSS", "MOBILE_FUSED", "wireless_fused", "LIVE GNSS", "QMC5883P"):
                            self.assertNotIn(jargon, scr_texts)
                        self.assertNotIn("?", scr_texts)

                    disp = TFTDisplay(handheld=True)

                    ui.handheld.go(Screen.NAVIGATION)
                    ui.render(disp)
                    nav_texts = " | ".join(op[5] for op in disp.ops if op[0] == "t")
                    self.assertIn("Position Available", nav_texts)
                    self.assertNotIn("GPS LOST", nav_texts)

                    # Verify North-up Radar arrow rotates with physical compass heading without confusing bearing
                    sources.physical.compass_sample(90.0, True, timestamp=wall[0])
                    rad_hdg = ui.radar.snapshot()
                    self.assertIsNotNone(rad_hdg["heading"])
                    ui.handheld.go(Screen.LUNAR_NAV)
                    ui.handheld.page = 0
                    ui.render(disp)
                    rad_texts = " | ".join(op[5] for op in disp.ops if op[0] == "t")
                    self.assertIn("Heading ", rad_texts)
                    self.assertIn("Position Available", rad_texts)
                    # Clear compass -> Heading returns to Unavailable, distance & bearing remain
                    sources.physical.disconnect_compass()

                    # Save Base at current location, walk ~22.2m north in 3s -> Return-to-Base active in Radar & AEGIS
                    ui.radar.change("here", {})
                    wall[0] += 3.0
                    mono[0] += 3.0
                    self.assertTrue(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 12.9718, "lon": 77.5946, "accuracy": 3.2, "time": wall[0], "provider": "fused", "mock": False})}'
                    ))
                    ui.radar.snapshot()
                    mono[0] += 1.0  # Allow Radar 0.65s smoothing transition to settle
                    rad2 = ui.radar.snapshot()
                    aeg2 = ui.aegis.evaluate()
                    self.assertIsNotNone(rad2["return"])
                    self.assertGreater(rad2["return"]["distance_m"], 20.0)
                    self.assertNotIn("Suppressed", aeg2["capabilities"]["return_to_base"])

                    # Disconnect suppresses guidance, reconnect restores it cleanly
                    recv._set_disconnected("Socket closed")
                    self.assertFalse(ui.radar.snapshot()["guidance_allowed"])
                    self.assertFalse(ui.navigation_state().has_position)

                    wall[0] += 1.0
                    mono[0] += 1.0
                    recv.connected = True
                    self.assertTrue(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 12.97215, "lon": 77.5946, "accuracy": 3.2, "time": wall[0], "provider": "fused", "mock": False})}'
                    ))
                    self.assertTrue(ui.radar.snapshot()["guidance_allowed"])
                    self.assertTrue(ui.navigation_state().has_position)

                    # Impossible 10-deg synthetic jump remains strictly rejected
                    wall[0] += 1.0
                    mono[0] += 1.0
                    self.assertTrue(recv.process_incoming_line(
                        f'#FUSED {json.dumps({"lat": 22.97215, "lon": 87.5946, "accuracy": 3.2, "time": wall[0], "provider": "fused", "mock": False})}'
                    ))
                    self.assertEqual(ui.position_report().state, PositionState.REJECTED)
                    self.assertFalse(ui.radar.snapshot()["guidance_allowed"])
                finally:
                    ui.close()
                    recv.close()


if __name__ == "__main__":
    unittest.main()
