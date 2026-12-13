import ctypes as c
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import zlib

from app import Action, HeadlessDisplayAdapter, Screen, SURVIVEXApp
from exo_render.atlas_stream import AtlasStream
from exo_render.spi3 import ACK, BLOCK, RAW, SMALL_RAW, VERSIONS, Reply, Sender, TransportError, encode, packet
from unoq_bridge import BridgeLink
from wokwi.display_adapter import IncrementalEncoder


def _make_pd17_block(
    key: int,
    *,
    status: int,
    mode: int = 2,
    seq: int = 1,
    offset: int = 0,
    completed: int = 0,
    painting: bool = False,
    present_completed: int = 0,
    present_us: int = 0,
    present_peak_us: int = 0,
    spi2_peak_us: int = 0,
    presented_seq: int = 0,
    discarded: int = 0,
    deferred: bool = True,
    block: int = 960,
) -> bytes:
    buf = bytearray(block)
    ACK.pack_into(
        buf,
        0,
        b"SA3" + bytes([VERSIONS[block]]),
        status,
        mode,
        1,
        0,
        key,
        seq,
        offset,
        completed,
        0,
        0,
        0,
        0,
    )
    buf[40:44] = b"PR16"
    struct.pack_into("<2I", buf, 44, block, int(deferred))
    buf[124:128] = b"PD17"
    struct.pack_into(
        "<7I",
        buf,
        128,
        int(painting),
        present_completed,
        present_us,
        present_peak_us,
        spi2_peak_us,
        presented_seq,
        discarded,
    )
    struct.pack_into("<I", buf, block - 4, zlib.crc32(buf[:-4]))
    return bytes(buf)


class _ScriptedDevice:
    def __init__(self, key: int, replies):
        self.key = key
        self.block = 960
        self.replies = list(replies)
        self.calls = 0

    def transfer(self, block: bytes) -> bytes:
        assert len(block) == self.block
        idx = min(self.calls, len(self.replies) - 1)
        self.calls += 1
        return self.replies[idx]


class Phase18PresentationTests(unittest.TestCase):
    def test_stale_pd17_ack_and_wait_presented(self):
        encoded_len = len(encode(bytes(SMALL_RAW), "indexed"))
        dev = _ScriptedDevice(
            100,
            [
                # Initial Sender.sync() poll
                _make_pd17_block(100, status=2, seq=4, offset=encoded_len, completed=1, painting=False, presented_seq=4),
                # 1st send chunk reply -> stale MISO shows prior completed=1, painting=False, presented_seq=4
                _make_pd17_block(100, status=2, seq=4, offset=encoded_len, completed=1, painting=False, presented_seq=4),
                # Poll after last chunk -> commit ack for seq=5, painting just started (False in 1-tx MISO lag)
                _make_pd17_block(100, status=2, seq=5, offset=encoded_len, completed=2, painting=False, presented_seq=4),
                # 1st wait_presented poll -> MCU is actively painting seq=5
                _make_pd17_block(100, status=2, seq=5, offset=encoded_len, completed=2, painting=True, presented_seq=4),
                # 2nd wait_presented poll -> still painting
                _make_pd17_block(100, status=2, seq=5, offset=encoded_len, completed=2, painting=True, presented_seq=4),
                # 3rd wait_presented poll -> presentation completed for seq=5
                _make_pd17_block(
                    100,
                    status=2,
                    seq=5,
                    offset=encoded_len,
                    completed=2,
                    painting=False,
                    present_completed=2,
                    present_us=120000,
                    present_peak_us=120000,
                    spi2_peak_us=118000,
                    presented_seq=5,
                    discarded=0,
                ),
            ],
        )
        sender = Sender(dev, 2, 100, gap_us=0)
        sender.send(bytes(SMALL_RAW), "indexed", token=7)
        self.assertEqual(sender.last.seq, 5)
        self.assertEqual(sender.last.presented_seq, 4)

        with patch("exo_render.spi3.time.sleep"):
            ack = sender.wait_presented(5)
        self.assertEqual(ack.presented_seq, 5)
        self.assertFalse(ack.painting)
        self.assertAlmostEqual(sender.last_present_s, 0.12, places=3)

    def test_atlas_done_wakes_wait_presented_without_extra_polls(self):
        encoded_len = len(encode(bytes(SMALL_RAW), "indexed"))
        dev = _ScriptedDevice(
            100,
            [
                _make_pd17_block(100, status=2, seq=0, offset=0, completed=0),
                _make_pd17_block(100, status=2, seq=0, offset=0, completed=0),
                _make_pd17_block(100, status=2, seq=1, offset=encoded_len, completed=1, painting=False, presented_seq=0),
            ],
        )
        sender = Sender(dev, 2, 100, gap_us=0)
        sender.last_present_s = 0.25
        sender.send(bytes(SMALL_RAW), "indexed", token=9)
        polls_before_wait = sender.stats["polls"]

        with patch.object(BridgeLink, "_worker"):
            link = BridgeLink(encoder_enabled=True)
        link.encoder = IncrementalEncoder("sess-18")
        stream = Mock()
        wake = threading.Event()
        presented = {"seq": 0}

        def notify(seq):
            presented["seq"] = seq
            wake.set()

        stream.notify_presented.side_effect = notify
        link.spi3 = stream

        # Wrong-session notification must be ignored
        self.assertTrue(link._event("atlas_done", "wrong-sess", 1, "", 1))
        self.assertEqual(presented["seq"], 0)

        def fire_done():
            time.sleep(0.03)
            self.assertTrue(link._event("atlas_done", "sess-18", 1, "", 2))

        t = threading.Thread(target=fire_done, daemon=True)
        t.start()
        try:
            ack = sender.wait_presented(
                1,
                wake_event=wake,
                is_presented=lambda s: presented["seq"] >= s,
                cancelled=lambda: False,
            )
            self.assertIsNotNone(ack)
            # Quiet scanout wait avoided extra SPI3 polls entirely
            self.assertEqual(sender.stats["polls"], polls_before_wait)
        finally:
            t.join(timeout=1)

    def test_presentation_and_wait_idle_timeouts_raise(self):
        busy = _make_pd17_block(100, status=2, seq=1, offset=1, completed=1, painting=True, presented_seq=0)
        dev = _ScriptedDevice(100, [busy])
        sender = Sender(dev, 2, 100, gap_us=0)
        with patch("exo_render.spi3.time.sleep"), \
             patch("exo_render.spi3.time.monotonic", side_effect=[0.0, 0.0, 0.2, 0.7]):
            with self.assertRaises(TransportError):
                sender.wait_idle(deadline_s=0.60)

        stale = _make_pd17_block(100, status=2, seq=2, offset=1, completed=1, painting=False, presented_seq=1)
        dev2 = _ScriptedDevice(100, [stale])
        sender2 = Sender(dev2, 2, 100, gap_us=0)
        with patch("exo_render.spi3.time.sleep"), \
             patch("exo_render.spi3.time.monotonic", side_effect=[0.0, 1.0, 2.0, 3.0]):
            with self.assertRaises(TransportError):
                sender2.wait_presented(2)

    def test_health_requires_confirmed_presentation_and_breaks_circular_grant(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            enc = IncrementalEncoder("sess-circ")
            try:
                enc.spi3_enabled = True
                h = ui.handheld
                h.atlas_gpu_active = True
                h.go(Screen.ATLAS)
                pkt = enc.frame(ui, 100)
                self.assertTrue(pkt)
                self.assertIn('"screen":"ATLAS"', pkt[0])
                enc.acknowledge(enc.pending[0])
                self.assertEqual(enc.baseline[0], "ATLAS")

                allow_present = threading.Event()
                sent_frame = threading.Event()
                health_log = []

                def wait_presented_block(seq, wake_event=None, is_presented=None, cancelled=None):
                    sent_frame.set()
                    allow_present.wait(2.0)
                    return Reply(2, 2, 1, 0, 100, seq, RAW, 1, 0, 0, 0, 0, True, (), False, 1, 50000, 50000, 48000, seq, 0)

                with patch.dict(os.environ, {"EXO_SPI3_GAP_US": "0", "EXO_SPI3_CODEC": "indexed", "EXO_SPI3_BLOCK": "960"}), \
                     patch("exo_render.atlas_stream.Device"), \
                     patch("exo_render.atlas_stream.Renderer") as ren, \
                     patch("exo_render.atlas_stream.Sender") as snd:
                    ren.return_value.__enter__.return_value.render.return_value = (bytes(RAW), None)
                    snd.return_value.last = Reply(2, 2, 1, 0, 100, 1, 0, 1, 0, 0, 0, 0, True, (), False, 0, 0, 0, 0, 0, 0)
                    snd.return_value.send.side_effect = lambda data, codec, token, cancelled: (
                        setattr(snd.return_value, "last", Reply(2, 2, 1, 0, 100, 2, RAW, 2, 0, 0, 0, 0, True, (), False, 0, 0, 0, 0, 0, 0))
                        or RAW
                    )
                    snd.return_value.wait_presented.side_effect = wait_presented_block

                    stream = AtlasStream(100, on_health=health_log.append)
                    try:
                        # Before physical confirmation: capable (not healthy, not in_fallback)
                        self.assertFalse(stream.healthy)
                        self.assertFalse(stream.in_fallback)

                        # BridgeLink sees capable=True -> can keep ATLAS grant active for frame 1
                        with patch.object(BridgeLink, "_worker"):
                            link = BridgeLink()
                        link.encoder = enc
                        link.spi3 = stream
                        link.confirmed = True
                        link.active = True
                        link.dirty = False
                        link.update(ui, dirty=False)
                        self.assertTrue(enc.spi3_enabled)
                        self.assertTrue(h.atlas_gpu_active)
                        self.assertFalse(h.atlas_gpu_confirmed)

                        self.assertTrue(sent_frame.wait(2.0))
                        # Frame sent over SPI3, still waiting for physical scanout confirmation
                        self.assertFalse(stream.healthy)

                        allow_present.set()
                        deadline = time.monotonic() + 2.0
                        while not stream.healthy and time.monotonic() < deadline:
                            time.sleep(0.01)
                        self.assertTrue(stream.healthy)
                        link.update(ui, dirty=False)
                        self.assertTrue(h.atlas_gpu_confirmed)
                        self.assertIn(True, health_log)
                    finally:
                        stream.close()
            finally:
                ui.close()

    def test_cancelled_frame_preserves_zero_faults_and_receiver_counts_discarded(self):
        # 1) C++ Receiver::accept counts discarded partial frame when superseded by newer seq
        with tempfile.TemporaryDirectory() as tmp:
            lib_path = Path(tmp) / "receiver.so"
            subprocess.run(
                [
                    "c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2",
                    "-shared", "-fPIC", str(Path(__file__).with_name("spi3_sim.cpp")),
                    "-o", str(lib_path),
                ],
                check=True,
            )
            rx = c.CDLL(str(lib_path))
            rx.exchange_rx.argtypes = [c.c_char_p, c.c_char_p, c.c_uint32, c.c_int]
            rx.exchange_rx.restype = rx.reset_rx.restype = None
            rx.reset_rx()

            def xfer(blk):
                out = c.create_string_buffer(BLOCK)
                rx.exchange_rx(blk, out, 10, 2)
                return Reply.parse(out.raw, 2, 123, BLOCK)

            # Send 1st chunk of seq=1 (token=10)
            xfer(packet(123, seq=1, token=10, fmt=0, data=b"\x01" * RAW, offset=0, digest=zlib.crc32(b"\x01" * RAW)))
            # Supersede mid-frame with seq=2 (token=11)
            xfer(packet(123, seq=2, token=11, fmt=0, data=b"\x02" * RAW, offset=0, digest=zlib.crc32(b"\x02" * RAW)))
            rep = xfer(packet(123, block=BLOCK))
            self.assertEqual(rep.discarded, 1)

        # 2) AtlasStream counts aborted_frames without failures on mid-frame cancel
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            enc = IncrementalEncoder("sess-abort")
            enc.spi3_enabled = True
            try:
                ui.handheld.atlas_gpu_active = True
                ui.handheld.go(Screen.ATLAS)
                pkt = enc.frame(ui, 100)
                self.assertTrue(pkt)
                enc.acknowledge(enc.pending[0])
                calls = {"n": 0}
                done = threading.Event()

                def send_effect(data, codec, token, cancelled):
                    calls["n"] += 1
                    if calls["n"] == 1:
                        return None  # aborted mid-frame due to camera update
                    done.set()
                    return RAW

                with patch.dict(os.environ, {"EXO_SPI3_GAP_US": "0", "EXO_SPI3_CODEC": "indexed", "EXO_SPI3_BLOCK": "960"}), \
                     patch("exo_render.atlas_stream.Device"), \
                     patch("exo_render.atlas_stream.Renderer") as ren, \
                     patch("exo_render.atlas_stream.Sender") as snd:
                    ren.return_value.__enter__.return_value.render.return_value = (bytes(RAW), None)
                    snd.return_value.last = Reply(2, 2, 1, 0, 100, 1, 0, 1, 0, 0, 0, 0, True, (), False, 0, 0, 0, 0, 0, 0)
                    snd.return_value.send.side_effect = send_effect
                    snd.return_value.wait_presented.side_effect = lambda seq, **kw: Reply(
                        2, 2, 1, 0, 100, seq, RAW, 1, 0, 0, 0, 0, True, (), False, 1, 2000, 2000, 1800, seq, 0
                    )
                    stream = AtlasStream(100)
                    try:
                        stream.update(ui, enc, True)
                        self.assertTrue(done.wait(2.0))
                        deadline = time.monotonic() + 1.0
                        while not stream.healthy and time.monotonic() < deadline:
                            time.sleep(0.01)
                        self.assertGreaterEqual(stream.aborted_frames, 1)
                        self.assertEqual(stream.failures, 0)
                        self.assertTrue(stream.healthy)
                    finally:
                        stream.close()
            finally:
                ui.close()

    def test_encoder_routing_fallback_atlas_menu_and_bridge_dispatch(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                h = ui.handheld
                # Verify ATLAS rotary encoder behavior in BOTH fallback and GPU modes
                for gpu_mode in (False, True):
                    h.go(Screen.HOME)
                    h.atlas_gpu_active = gpu_mode
                    h.go(Screen.ATLAS)
                    self.assertEqual(h.page, 0)
                    z0 = h.atlas_zoom
                    h.key(Action.ENC_CW, "")
                    self.assertGreater(h.atlas_zoom, z0)
                    z1 = h.atlas_zoom
                    h.key(Action.ENC_CCW, "")
                    self.assertLess(h.atlas_zoom, z1)

                    # ENC_PRESS on globe opens Exploration Menu (page 2)
                    h.key(Action.ENC_PRESS, "")
                    self.assertEqual(ui.current_screen, Screen.ATLAS)
                    self.assertEqual(h.page, 2)

                    # ENC_PRESS inside Exploration Menu returns to Globe (page 0)
                    h.key(Action.ENC_PRESS, "")
                    self.assertEqual(ui.current_screen, Screen.ATLAS)
                    self.assertEqual(h.page, 0)

                    # ENC_PRESS inside Lunar Sites list (page 1) also returns to Globe (page 0)
                    h.page = 1
                    h.key(Action.ENC_PRESS, "")
                    self.assertEqual(ui.current_screen, Screen.ATLAS)
                    self.assertEqual(h.page, 0)

                # Outside ATLAS: ENC_CW -> DOWN, ENC_CCW -> UP, ENC_PRESS -> BACK
                h.go(Screen.HOME)
                h.go(Screen.STATUS)
                h.page = 0
                ui.render(HeadlessDisplayAdapter())
                h.focus = 0
                h.key(Action.ENC_CW, "")
                self.assertGreater(h.focus, 0)
                h.key(Action.ENC_CCW, "")
                self.assertEqual(h.focus, 0)
                h.key(Action.ENC_PRESS, "")
                self.assertEqual(ui.current_screen, Screen.HOME)

                # BridgeLink must not drop ENC_PRESS due to transient touch_layouts delta mismatch
                with patch.object(BridgeLink, "_worker"):
                    link = BridgeLink(encoder_enabled=True)
                link._new_session()
                link.sending = True
                link.confirmed = True
                h.go(Screen.ATLAS)
                h.page = 0
                link.touch_layouts[999] = (h.view_number + 5, h.context(), ())
                self.assertTrue(link._event("action", link.encoder.session, 998, "ENC_PRESS", 1))
                link.update(ui, dirty=False)
                self.assertEqual(link.suppressed_actions, 0)
                self.assertEqual(ui.current_screen, Screen.ATLAS)
                self.assertEqual(h.page, 2)
            finally:
                ui.close()


if __name__ == "__main__":
    unittest.main()
