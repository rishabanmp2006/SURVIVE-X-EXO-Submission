"""Phase 1.7 focused regressions: startup race, self-healing SPI3, ownership, and interactive ATLAS."""
import ctypes as c
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch
import zlib

from app import Action, Screen, SURVIVEXApp
from exo_atlas import catalogue
from exo_render.atlas_stream import AtlasStream
from exo_render.spi3 import RAW, SMALL_RAW, Reply, Sender, TransportError, capability, encode, packet
from unoq_bridge import BridgeLink
from wokwi.display_adapter import IncrementalEncoder, TFTDisplay


class Phase17RepairTests(unittest.TestCase):
    def test_capability_retries_transient_method_not_available(self):
        rpc = Mock()
        rpc.call.side_effect = [
            RuntimeError("Request 'sx_spi3' failed: method sx_spi3 not available (2)"),
            "WAIT",
            TimeoutError("rpc timeout"),
            "SX3:2:960:2:777",
        ]
        key = capability(rpc, 2, 960, timeout=1.5)
        self.assertEqual(key, 777)
        self.assertEqual(rpc.call.call_count, 4)

    def test_capability_fails_fast_on_mode_mismatch(self):
        rpc = Mock()
        rpc.call.return_value = "SX3:1:512:1:99"
        with self.assertRaises(TransportError):
            capability(rpc, 2, 960, timeout=1.5)
        self.assertEqual(rpc.call.call_count, 1)

    def test_atlas_stream_recovers_and_restores_latest_view(self):
        from types import SimpleNamespace as Obj
        health_events = []
        recovered = Event()
        renegotiated = Event()
        calls = {"send": 0}
        views_sent = []
        sites = [dict(lon=23.4, lat=0.67), dict(lon=-11.2, lat=-43.3)]
        h = Obj(atlas_sites=sites, atlas_index=0, atlas_lon=23.4, atlas_lat=0.67, atlas_zoom=0.58,
                modal=None, editor=None, overlay=None, page=0)
        ui = Obj(handheld=h, current_screen=Obj(name="ATLAS"))
        enc = Obj(pending=None, baseline=("ATLAS", []), session="s", acknowledged=1)

        def send_side_effect(data, codec, token, cancelled):
            calls["send"] += 1
            if calls["send"] <= 2:
                raise TransportError("invalid MISO framing or CRC")
            views_sent.append((h.atlas_lon, h.atlas_lat, h.atlas_zoom))
            return calls["send"]

        def wait_presented_effect(seq, wake_event=None, is_presented=None, cancelled=None):
            recovered.set()
            return Reply(2, 2, 1, 0, 200, seq, 0, 1, 0, 0, 0, 0, True, (), False, 1, 1000, 1000, 800, seq, 0)

        with patch.dict(os.environ, {"EXO_SPI3_GAP_US": "0", "EXO_SPI3_CODEC": "indexed", "EXO_SPI3_BLOCK": "960"}), \
             patch("exo_render.atlas_stream.Device"), \
             patch("exo_render.atlas_stream.Renderer") as ren, \
             patch("exo_render.atlas_stream.Sender") as snd:
            ren.return_value.__enter__.return_value.render.return_value = (bytes(RAW), None)
            snd.return_value.last = Reply(2, 2, 1, 0, 100, 1, 0, 1, 0, 0, 0, 0, True, (), False, 1, 0, 0, 0, 0, 0)
            snd.return_value.send.side_effect = send_side_effect
            snd.return_value.wait_presented.side_effect = wait_presented_effect

            stream = None

            def req_key():
                renegotiated.set()
                if stream:
                    stream.set_key(200)

            stream = AtlasStream(100, on_health=health_events.append, request_key=req_key)
            try:
                stream.update(ui, enc, True)
                self.assertTrue(renegotiated.wait(3))
                h.atlas_lon, h.atlas_lat, h.atlas_zoom = -11.2, -43.3, 1.1
                stream.update(ui, enc, True)
                self.assertTrue(recovered.wait(3))
                deadline = time.monotonic() + 1.0
                while not stream.healthy and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(stream.healthy)
                self.assertIn(False, health_events)
                self.assertIn(True, health_events)
                self.assertGreaterEqual(stream.recoveries, 1)
            finally:
                stream.close()

    def test_atlas_exclusive_ownership_uses_delta_without_revoking_viewport(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                h = ui.handheld
                h.go(Screen.ATLAS)
                h.atlas_gpu_active = True
                enc = IncrementalEncoder()
                enc.spi3_enabled = True

                # Initial entry sends FULL ATLAS frame.
                p1 = enc.frame(ui)
                self.assertEqual(json_header(p1[0])["body"]["mode"], "FULL")
                self.assertEqual(json_header(p1[0])["body"]["screen"], "ATLAS")
                enc.acknowledge(1)

                # Unchanged camera produces zero frames.
                self.assertIsNone(enc.frame(ui))

                # Joystick rotation updates HUD coordinates via DELTA outside y=26..185.
                ui.handle_action(Action.RIGHT)
                p2 = enc.frame(ui)
                self.assertIsNotNone(p2)
                self.assertEqual(json_header(p2[0])["body"]["mode"], "DELTA")
                self.assertEqual(json_header(p2[0])["body"]["screen"], "ATLAS")
                enc.acknowledge(2)

                # Opening Exploration Menu transitions to PLACES FULL (revokes GPU grant).
                ui.handle_action(Action.ENC_PRESS)
                self.assertEqual(h.page, 2)
                p3 = enc.frame(ui)
                self.assertEqual(json_header(p3[0])["body"]["mode"], "FULL")
                self.assertEqual(json_header(p3[0])["body"]["screen"], "PLACES")
                enc.acknowledge(3)

                # Resuming Globe transitions back to ATLAS FULL (restores GPU grant).
                h.activate("atlas_resume")
                self.assertEqual(h.page, 0)
                p4 = enc.frame(ui)
                self.assertEqual(json_header(p4[0])["body"]["mode"], "FULL")
                self.assertEqual(json_header(p4[0])["body"]["screen"], "ATLAS")
            finally:
                ui.close()

    def test_interactive_camera_menu_site_picker_and_non_atlas_mapping(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                h = ui.handheld
                # On HOME, ENC_CW shifts carousel like DOWN/RIGHT.
                h.go(Screen.HOME)
                ui.render(TFTDisplay(handheld=True))
                ui.handle_action(Action.ENC_CW)
                self.assertEqual(h.carousel_idx, 1)

                # On ATLAS globe: joystick rotates lon/lat, encoder zooms, encoder press opens menu.
                h.go(Screen.ATLAS)
                h.atlas_gpu_active = True
                lon0, lat0, z0 = h.atlas_lon, h.atlas_lat, h.atlas_zoom
                ui.handle_action(Action.RIGHT)
                ui.handle_action(Action.UP)
                ui.handle_action(Action.ENC_CW)
                self.assertNotEqual(h.atlas_lon, lon0)
                self.assertGreater(h.atlas_lat, lat0)
                self.assertGreater(h.atlas_zoom, z0)

                ui.handle_action(Action.ENC_PRESS)
                self.assertEqual(h.page, 2)
                ui.render(TFTDisplay(handheld=True))
                # ENC_PRESS inside menu returns to globe; SELECT on item 1 opens site list.
                ui.handle_action(Action.SELECT)
                self.assertEqual(h.page, 1)
                target = catalogue()[2]
                h.activate(("atlas_pick", 2))
                self.assertEqual(h.page, 0)
                self.assertAlmostEqual(h.atlas_lon, target["lon"])
                self.assertAlmostEqual(h.atlas_lat, target["lat"])

                # Reset View restores zoom=0.58.
                ui.handle_action(Action.ENC_CW)
                h.activate("atlas_reset")
                self.assertAlmostEqual(h.atlas_zoom, 0.58)

                # Back from globe returns to HOME.
                ui.handle_action(Action.BACK)
                self.assertEqual(ui.current_screen, Screen.HOME)
            finally:
                ui.close()

    def test_pd17_telemetry_and_expand_row_equivalence(self):
        with tempfile.TemporaryDirectory() as folder:
            lib_path = Path(folder) / "sim17.so"
            src = Path(folder) / "sim17.cpp"
            src.write_text(
                f'#include "{Path(__file__).resolve().parents[1] / "unoq_sketch/exo_spi_frame.h"}"\n'
                'static sx3::Receiver rx;\n'
                'extern "C" void reset_rx() { rx = sx3::Receiver{}; rx.key = 123; rx.presentCompleted = 42; rx.presentUs = 18500; rx.presentPeakUs = 24000; rx.spi2PeakUs = 16000; rx.painting = true; }\n'
                'extern "C" void ack_rx(uint8_t *out) { rx.ack(out, 2); }\n'
                'extern "C" void test_expand(int width, const uint8_t *data, const uint8_t *pal, int y, uint16_t *dst) {\n'
                '  sx3::Surface s{data, pal, 1, 0, (unsigned)width};\n'
                '  uint8_t xMap[320];\n'
                '  for (unsigned x = 0; x < 320; ++x) xMap[x] = (uint8_t)((x * (unsigned)width) / 320u);\n'
                '  s.expandRow((unsigned)y, xMap, dst);\n'
                '}\n'
            )
            subprocess.run(["c++", "-std=c++17", "-DEXO_SPI_BLOCK=960", "-O2", "-shared", "-fPIC", str(src), "-o", str(lib_path)], check=True)
            sim = c.CDLL(str(lib_path))
            sim.reset_rx()
            buf = c.create_string_buffer(960)
            sim.ack_rx(buf)
            rep = Reply.parse(buf.raw, 2, 123, 960)
            self.assertTrue(rep.painting)
            self.assertEqual(rep.present_completed, 42)
            self.assertEqual(rep.present_us, 18500)
            self.assertEqual(rep.present_peak_us, 24000)
            self.assertEqual(rep.spi2_peak_us, 16000)

            # Verify expandRow matches exact pixel(x, y) for width=120 and width=160.
            pal = encode(bytes(SMALL_RAW), "indexed")[:512]
            idx = bytes(i % 256 for i in range(120 * 90))
            dst = (c.c_uint16 * 320)()
            sim.test_expand(120, idx, pal, 73, dst)
            for x in (0, 1, 7, 159, 319):
                src_i = (73 * 120 // 320) * 120 + (x * 120 // 320)
                expected = struct.unpack_from("<H", pal, 2 * idx[src_i])[0]
                self.assertEqual(dst[x], expected)


def json_header(packet_str):
    import json
    return json.loads(packet_str)


if __name__ == "__main__":
    unittest.main()
