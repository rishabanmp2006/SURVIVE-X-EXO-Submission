"""Phase 1.9 focused regressions: RouterBridge-gated streaming, stale pipelined acks,
stable ATLAS viewport grant tokens, same-key renegotiation, transient retention, and HUD/SPI3 serialization.
"""
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zlib

from app import Action, Screen, SURVIVEXApp
from exo_render.atlas_stream import AtlasStream
from exo_render.spi3 import ACK, RAW, SMALL_RAW, VERSIONS, Reply, Sender, TransportError, encode, packet
from unoq_bridge import BridgeLink
from wokwi.display_adapter import IncrementalEncoder


def _pd17_block(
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


class _RecordingDevice:
    def __init__(self, key: int, block: int = 960):
        self.key = key
        self.block = block
        self.tx_packets = []
        self.poll_packets = 0
        self.chunk_packets = 0
        self.last_seq = 0
        self.presented_seq = 0
        self.completed = 0
        self.pending_arm = None

    def transfer(self, blk: bytes) -> bytes:
        assert len(blk) == self.block
        self.tx_packets.append(blk)
        has_data = blk[4] != 0
        # Return pipelined reply armed BEFORE this transfer
        if self.pending_arm is None:
            miso = _pd17_block(
                self.key, status=0, seq=0, offset=0, completed=0,
                painting=False, presented_seq=0, block=self.block,
            )
        else:
            miso = self.pending_arm

        # Simulate MCU Receiver::accept() arming the NEXT MISO reply
        if not has_data:
            self.poll_packets += 1
            self.pending_arm = _pd17_block(
                self.key, status=7 if self.last_seq else 0, seq=self.last_seq,
                offset=0, completed=self.completed, painting=False,
                presented_seq=self.presented_seq, present_us=266000 if self.presented_seq else 0,
                block=self.block,
            )
        else:
            self.chunk_packets += 1
            seq = struct.unpack_from("<I", blk, 12)[0]
            total = struct.unpack_from("<I", blk, 20)[0]
            off = struct.unpack_from("<I", blk, 24)[0]
            n = struct.unpack_from("<I", blk, 32)[0]
            self.last_seq = seq
            nxt = off + n
            st = 7 if nxt == total else 1
            # Note: armed MISO before presentAtlas() STILL has previous presented_seq (pipelined lag!)
            self.pending_arm = _pd17_block(
                self.key, status=st, seq=seq, offset=nxt, completed=self.completed,
                painting=False, presented_seq=self.presented_seq,
                present_us=266000 if self.presented_seq else 0, block=self.block,
            )
        return miso

    def close(self):
        pass


class Phase19StreamingTests(unittest.TestCase):
    def test_routerbridge_gated_streaming_zero_scanout_polls_and_one_chunk_frame(self):
        # Solid 120x90 frame compresses <= 920 bytes (single SPI3 packet!)
        small_one_chunk = bytes(SMALL_RAW)
        self.assertLessEqual(len(encode(small_one_chunk, "indexed")), 920)
        dev = _RecordingDevice(key=321, block=960)
        sender = Sender(dev, 2, 321, gap_us=0)
        sender.poll_commit = False
        polls_after_sync = dev.poll_packets
        self.assertEqual(polls_after_sync, 1)

        wake = threading.Event()
        presented = {"seq": 0}

        # Frame 1: 1 chunk only -> offset=0 MISO still carries seq=0!
        n = sender.send(small_one_chunk, "indexed", token=77)
        self.assertEqual(n, len(encode(small_one_chunk, "indexed")))
        self.assertEqual(sender.sent_seq, 1)
        # ZERO polls sent after the final chunk!
        self.assertEqual(dev.poll_packets, polls_after_sync)

        # Simulated MCU presents seq=1 and notifies via BridgeLink -> atlas_done
        def mark_presented():
            time.sleep(0.03)
            # Wrong seq does not satisfy seq=1
            presented["seq"] = 0
            wake.set()
            time.sleep(0.02)
            dev.presented_seq = 1
            dev.completed = 1
            presented["seq"] = 1
            wake.set()

        t = threading.Thread(target=mark_presented, daemon=True)
        t.start()
        try:
            ack = sender.wait_presented(
                sender.sent_seq,
                wake_event=wake,
                is_presented=lambda s: presented["seq"] >= s,
                cancelled=lambda: False,
            )
            self.assertIsNotNone(ack)
            # Still zero SPI3 polls during and after LCD scanout!
            self.assertEqual(dev.poll_packets, polls_after_sync)
        finally:
            t.join(timeout=1.0)

        # Frame 2 starts without extra poll even if prior last had painting=True (stale pipelined)
        sender.last = _pd17_block(321, status=7, seq=1, painting=True, presented_seq=0, block=960)
        sender.last = Reply.parse(sender.last, 2, 321, 960)
        sender.wait_idle()
        self.assertEqual(dev.poll_packets, polls_after_sync)

        n2 = sender.send(small_one_chunk, "indexed", token=77)
        self.assertGreater(n2, 0)
        self.assertEqual(sender.sent_seq, 2)
        self.assertEqual(dev.poll_packets, polls_after_sync)

    def test_stale_pipelined_reply_timeout_flush_recovery(self):
        # Simulate missed atlas_done where 1st poll is pipelined stale and 2nd poll has live presented_seq
        stale = _pd17_block(100, status=7, seq=1, offset=0, completed=1, painting=True, presented_seq=0)
        live = _pd17_block(100, status=2, seq=1, offset=0, completed=1, painting=False, presented_seq=1, present_us=267000)

        class _PipeDev:
            block = 960
            calls = 0

            def transfer(self, blk):
                self.calls += 1
                if self.calls == 1:
                    return stale  # initial sync
                if self.calls == 2:
                    return stale  # post-deadline poll 1 (stale pipelined)
                return live       # post-deadline poll 2 (live MCU state)

        dev = _PipeDev()
        sender = Sender(dev, 2, 100, gap_us=0)
        sender.poll_commit = False
        wake = threading.Event()
        with patch("exo_render.spi3.time.monotonic", side_effect=[0.0, 0.0, 2.0, 2.0]):
            ack = sender.wait_presented(1, wake_event=wake, is_presented=lambda s: False)
        self.assertEqual(ack.presented_seq, 1)
        self.assertAlmostEqual(sender.last_present_s, 0.267, places=3)

    def test_atlas_grant_token_stable_across_delta_and_updates_on_full(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                h = ui.handheld
                h.go(Screen.ATLAS)
                h.atlas_gpu_active = True
                enc = IncrementalEncoder("sess-p19")
                enc.spi3_enabled = True

                # Initial FULL entry establishes atlas_token
                p1 = enc.frame(ui, 100)
                self.assertEqual(json.loads(p1[0])["body"]["mode"], "FULL")
                enc.acknowledge(1)
                tok1 = enc.atlas_token
                self.assertNotEqual(tok1, 0)
                self.assertEqual(tok1, zlib.crc32(b"sess-p19") ^ 1)

                # Multiple rotation/zoom + HUD changes stay DELTA and keep SAME atlas_token
                for fid, act in enumerate((Action.RIGHT, Action.UP, Action.ENC_CW), start=2):
                    ui.handle_action(act)
                    pkts = enc.frame(ui, 100 + fid)
                    self.assertIsNotNone(pkts)
                    hdr = json.loads(pkts[0])["body"]
                    self.assertEqual(hdr["mode"], "DELTA")
                    self.assertEqual(hdr["screen"], "ATLAS")
                    enc.acknowledge(fid)
                    self.assertEqual(enc.atlas_token, tok1)
                    self.assertEqual(enc.atlas_grant_id, 1)

                # Leaving ATLAS to menu (PLACES FULL) clears atlas_token
                ui.handle_action(Action.ENC_PRESS)
                p_menu = enc.frame(ui, 200)
                self.assertEqual(json.loads(p_menu[0])["body"]["screen"], "PLACES")
                enc.acknowledge(5)
                self.assertEqual(enc.atlas_token, 0)

                # Returning to ATLAS generates a NEW stable grant generation token
                h.activate("atlas_resume")
                p_back = enc.frame(ui, 300)
                self.assertEqual(json.loads(p_back[0])["body"]["screen"], "ATLAS")
                self.assertEqual(json.loads(p_back[0])["body"]["mode"], "FULL")
                enc.acknowledge(6)
                self.assertNotEqual(enc.atlas_token, 0)
                self.assertNotEqual(enc.atlas_token, tok1)
                self.assertEqual(enc.atlas_token, zlib.crc32(b"sess-p19") ^ 6)
            finally:
                ui.close()

    def test_same_key_renegotiation_uses_response_generation(self):
        stream = AtlasStream(100, request_key=lambda: stream.set_key(100))
        try:
            t0 = time.monotonic()
            key = stream._renegotiate_key(100)
            elapsed = time.monotonic() - t0
            self.assertEqual(key, 100)
            self.assertLess(elapsed, 0.3)
        finally:
            stream.close()

    def test_transient_recovery_retains_moon_until_threshold(self):
        from types import SimpleNamespace as Obj
        sites = [dict(lon=23.4, lat=0.67)]
        h = Obj(atlas_sites=sites, atlas_index=0, atlas_lon=23.4, atlas_lat=0.67, atlas_zoom=0.58,
                modal=None, editor=None, overlay=None, page=0)
        ui = Obj(handheld=h, current_screen=Obj(name="ATLAS"))
        enc = Obj(pending=None, baseline=("ATLAS", []), session="s", acknowledged=1, atlas_token=555)

        stage = {"n": 0}
        entered_fallback = threading.Event()
        retained_after_err = []

        def send_effect(data, codec, token, cancelled):
            stage["n"] += 1
            if stage["n"] == 1:
                return 1000  # Frame 1 succeeds
            raise TransportError("transient glitch")

        def wait_presented_effect(seq, wake_event=None, is_presented=None, cancelled=None):
            return Reply(2, 2, 1, 0, 100, seq, 0, 1, 0, 0, 0, 0, True, (), False, 1, 1000, 1000, 900, seq, 0)

        with patch.dict(os.environ, {"EXO_SPI3_GAP_US": "0", "EXO_SPI3_CODEC": "indexed", "EXO_SPI3_BLOCK": "960"}), \
             patch("exo_render.atlas_stream.Device"), \
             patch("exo_render.atlas_stream.Renderer") as ren, \
             patch("exo_render.atlas_stream.Sender") as snd:
            ren.return_value.__enter__.return_value.render.return_value = (bytes(RAW), None)
            snd.return_value.last = Reply(2, 2, 1, 0, 100, 1, 0, 1, 0, 0, 0, 0, True, (), False, 1, 0, 0, 0, 0, 0)
            snd.return_value.send.side_effect = send_effect
            snd.return_value.wait_presented.side_effect = wait_presented_effect

            def on_health(healthy):
                if not healthy and stream.recoveries < stream.FALLBACK_THRESHOLD:
                    retained_after_err.append(stream.in_fallback)
                if stream.in_fallback:
                    entered_fallback.set()

            stream = AtlasStream(
                100,
                on_health=on_health,
                request_key=lambda: stream.set_key(100),
            )
            try:
                stream.FALLBACK_THRESHOLD = 3
                stream.update(ui, enc, True)
                deadline = time.monotonic() + 2.0
                while not stream.healthy and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(stream.healthy)

                # Trigger new view to observe failures 1 & 2 retaining in_fallback=False, then #3 entering fallback
                h.atlas_lon = 25.0
                stream.update(ui, enc, True)
                self.assertTrue(entered_fallback.wait(5.0))
                self.assertIn(False, retained_after_err)
                self.assertGreaterEqual(stream.failures, 3)
            finally:
                stream.close()

    def test_hud_redraw_and_spi3_transfers_are_mutually_exclusive(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                with patch.object(BridgeLink, "_worker"):
                    link = BridgeLink(encoder_enabled=True)
                link._new_session()
                while not link.work.empty():
                    link.work.get_nowait()
                link.connected = True
                link.confirmed = True
                link.sending = False
                ui.handheld.go(Screen.ATLAS)

                with patch.dict(os.environ, {"EXO_SPI3_GAP_US": "0", "EXO_SPI3_CODEC": "indexed", "EXO_SPI3_BLOCK": "960"}), \
                     patch("exo_render.atlas_stream.Device"), \
                     patch("exo_render.atlas_stream.Renderer") as ren, \
                     patch("exo_render.atlas_stream.Sender") as snd:
                    ren.return_value.__enter__.return_value.render.return_value = (bytes(RAW), None)
                    snd.return_value.last = Reply(2, 2, 1, 0, 100, 1, 0, 1, 0, 0, 0, 0, True, (), False, 0, 0, 0, 0, 0, 0)

                    overlap_detected = False
                    allow_present = threading.Event()
                    tx_started = threading.Event()

                    def send_side(data, codec, token, cancelled):
                        nonlocal overlap_detected
                        if stream._hud_busy or link.encoder.pending:
                            overlap_detected = True
                        tx_started.set()
                        return len(data)

                    def wait_pres(seq, wake_event=None, is_presented=None, cancelled=None):
                        allow_present.wait(2.0)
                        return Reply(2, 2, 1, 0, 100, seq, 0, 1, 0, 0, 0, 0, True, (), False, 1, 50000, 50000, 40000, seq, 0)

                    snd.return_value.send.side_effect = send_side
                    snd.return_value.wait_presented.side_effect = wait_pres

                    stream = AtlasStream(100, on_tx_idle=link.touch_wake.set)
                    try:
                        link.spi3 = stream
                        # Initial FULL ATLAS entry + ack (drain work queue as _worker would)
                        link.update(ui, dirty=True)
                        self.assertIsNotNone(link.encoder.pending)
                        fid1 = link.encoder.pending[0]
                        while not link.work.empty():
                            link.work.get_nowait()
                        link.sending = False
                        link.encoder.acknowledge(fid1)

                        link.update(ui, dirty=False)
                        self.assertTrue(tx_started.wait(2.0))
                        self.assertTrue(stream.tx_busy())

                        # User rotates joystick -> dirty=True while SPI3 frame is scanning out!
                        ui.handle_action(Action.RIGHT)
                        link.touch_wake.clear()
                        link.update(ui, dirty=True)
                        # HUD frame MUST be deferred while SPI3/SPI2 is active!
                        self.assertIsNone(link.encoder.pending)
                        self.assertFalse(link.sending)

                        # Finish SPI3 presentation -> on_tx_idle wakes link -> HUD sends now!
                        allow_present.set()
                        self.assertTrue(link.touch_wake.wait(2.0))
                        deadline = time.monotonic() + 1.0
                        while stream.tx_busy() and time.monotonic() < deadline:
                            time.sleep(0.005)
                        self.assertFalse(stream.tx_busy())

                        link.update(ui, dirty=False)
                        self.assertIsNotNone(link.encoder.pending)
                        self.assertTrue(link.sending)
                        self.assertFalse(overlap_detected)
                    finally:
                        allow_present.set()
                        stream.close()
            finally:
                ui.close()


if __name__ == "__main__":
    unittest.main()
