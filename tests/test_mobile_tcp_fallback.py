"""Regressions reproducing observed UNO Q mobile TCP 8888 phone GPS sequence."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import navigation as nav
from app import SURVIVEXApp
from exo_position import PositionState
from sensor_sources import SensorSources
from test_wireless_gnss import sentence
from wireless_gnss import DEFAULT_TOKEN, WirelessGNSSReceiver


class MobileTcpFallbackTests(unittest.TestCase):
    def test_observed_phone_sequence_and_dual_talker_resilience(self):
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
                    recv.connected = True
                    ui.sensor_mode = nav.SensorMode.LIVE_GNSS
                    # Save destination cleanly before any GPS origin exists
                    dest = ui.radar.search("Electronic City", None)[0]
                    ui.radar.change("target", dest)
                    self.assertFalse(ui.radar.snapshot()["guidance_allowed"])

                    # 1. GNGGA quality 0, 0 sats, empty HDOP -> strictly rejected, no fix
                    gngga_q0 = sentence("GNGGA,172500.00,,,,,0,00,,,M,,M,,").decode().strip()
                    self.assertFalse(recv.process_incoming_line(gngga_q0))
                    self.assertTrue(recv.process_incoming_line("#STATUS HEARTBEAT"))
                    self.assertFalse(sources.gps().has_fix)
                    self.assertEqual(sources.wireless.reject_counts["quality_zero"], 1)

                    # 2. GNGGA quality 1, 8 sats, HDOP 7.44 (>5.0) -> safety threshold rejects it
                    wall[0] += 1.0
                    mono[0] += 1.0
                    gngga_high_hdop = sentence(
                        "GNGGA,172501.00,1308.0629,N,07734.0922,E,1,08,7.44,821.2,M,-85.0,M,,"
                    ).decode().strip()
                    self.assertFalse(recv.process_incoming_line(gngga_high_hdop))
                    self.assertFalse(sources.gps().has_fix)
                    self.assertEqual(sources.wireless.reject_counts["high_hdop"], 1)

                    # 3. GNGGA quality 1, 8 sats, HDOP 3.12 -> accepted as Mobile TCP GPS fallback
                    wall[0] += 1.0
                    mono[0] += 1.0
                    gngga_ok = sentence(
                        "GNGGA,172502.00,1308.0629,N,07734.0922,E,1,08,3.12,821.2,M,-85.0,M,,"
                    ).decode().strip()
                    self.assertTrue(recv.process_incoming_line(gngga_ok))
                    self.assertTrue(sources.gps().has_fix)
                    self.assertEqual(sources.selected, "wireless")
                    self.assertEqual(ui.active_gps_source_label(), "Mobile GNSS (Phone)")

                    # 4. GPGGA (11 sats, HDOP 2.5) + PUBX,00 (G3, 9.9m) -> VALID fix & auto guidance
                    wall[0] += 1.0
                    mono[0] += 1.0
                    gpgga_ok = sentence(
                        "GPGGA,172503.00,1308.0629,N,07734.0922,E,1,11,2.5,821.2,M,-85.0,M,,"
                    ).decode().strip()
                    pubx_ok = sentence(
                        "PUBX,00,172503.00,1308.0629,N,07734.0922,E,821.2,G3,9.9,14.0,0.0,0.0,0.0,0.0,0.00,0.00,0.00,11,0,0"
                    ).decode().strip()
                    self.assertTrue(recv.process_incoming_line(gpgga_ok))
                    self.assertTrue(recv.process_incoming_line(pubx_ok))
                    self.assertTrue(recv.process_incoming_line("#STATUS HEARTBEAT"))

                    rep = ui.position_report()
                    self.assertEqual(rep.state, PositionState.VALID)
                    self.assertEqual(rep.uncertainty_m, 9.9)
                    self.assertEqual(rep.source, "PHONE_GNSS")
                    self.assertEqual(rep.source_detail, "Mobile GNSS (Phone)")
                    self.assertTrue(rep.guidance_allowed)

                    snap = ui.radar.snapshot()
                    self.assertTrue(snap["guidance_allowed"])
                    self.assertIsNotNone(snap["target"]["distance_m"])
                    self.assertIsNotNone(snap["target"]["bearing_deg"])

                    # 5. Concurrent poor GNGGA (HDOP 7.44 or q=0 or empty HDOP) must NOT wipe valid GPGGA!
                    self.assertFalse(recv.process_incoming_line(
                        sentence("GNGGA,172503.20,1308.0629,N,07734.0922,E,1,08,7.44,821.2,M,-85.0,M,,").decode().strip()
                    ))
                    self.assertFalse(recv.process_incoming_line(
                        sentence("GNGGA,172503.40,,,,,0,00,,,M,,M,,").decode().strip()
                    ))
                    self.assertTrue(sources.gps().has_fix)
                    self.assertEqual(sources.gps().hdop, 2.5)
                    self.assertEqual(sources.gps().accuracy_m, 9.9)

                    # 6. Sustained 60-second operation with GPGGA + PUBX + interleaved GNGGA/HEARTBEAT
                    for step in range(1, 61):
                        wall[0] += 1.0
                        mono[0] += 1.0
                        sec = 3 + step
                        hhmmss = f"17{25 + sec // 60:02d}{sec % 60:02d}.00"
                        self.assertTrue(recv.process_incoming_line("#STATUS HEARTBEAT"))
                        self.assertTrue(recv.process_incoming_line(
                            sentence(f"GPGGA,{hhmmss},1308.0629,N,07734.0922,E,1,11,2.5,821.2,M,-85.0,M,,").decode().strip()
                        ))
                        self.assertTrue(recv.process_incoming_line(
                            sentence(f"PUBX,00,{hhmmss},1308.0629,N,07734.0922,E,821.2,G3,9.8,14.0,0.0,0.0,0.0,0.0,0.00,0.00,0.00,11,0,0").decode().strip()
                        ))
                        recv.check_watchdog()
                        self.assertTrue(sources.gps().has_fix)
                        self.assertEqual(sources.selected, "wireless")
                        self.assertEqual(ui.position_report().state, PositionState.VALID)

                    diag = recv.get_diagnostics()
                    self.assertGreaterEqual(diag["heartbeats_received"], 62)
                    self.assertGreaterEqual(diag["pubx_applied"], 60)
                    self.assertEqual(diag["checksum_errors"], 0)

                    # 7. Mobile-first priority: physical NEO-6M does NOT override active mobile GNSS,
                    #    and takes over as optional fallback only after mobile expires (>3.0s)
                    phys_gga = sentence("GNGGA,172604.00,1258.2960,N,07735.6760,E,1,09,0.9,920.0,M,-85.0,M,,")
                    self.assertEqual(sources.physical.feed_nmea(phys_gga), 1)
                    self.assertEqual(ui.position_report().source_detail, "Mobile GNSS (Phone)")
                    self.assertEqual(sources.selected, "wireless")

                    # 8. Staleness watchdog clears mobile fix after >3.0s -> falls back to optional physical
                    wall[0] += 3.5
                    mono[0] += 3.5
                    recv.check_watchdog()
                    self.assertFalse(sources.wireless.gps().has_fix)
                    # Optional physical also expired after 3.5s -> no fix cleanly
                    self.assertFalse(sources.gps().has_fix)
                    self.assertIsNone(sources.selected)
                finally:
                    ui.close()
                    recv.close()


if __name__ == "__main__":
    unittest.main()
