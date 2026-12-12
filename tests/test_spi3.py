"""Run the exact embedded parser against the Linux sender in process."""
import ctypes as c
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import zlib

from exo_render.spi3 import (BLOCK, CODECS, MASK, PAYLOAD, RAW, Reply, Sender,
                             TransportError, capability, encode, packet)


class WireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        lib = Path(tmp.name)/'receiver.so'
        subprocess.run(['c++','-std=c++17','-Wall','-Wextra','-Werror','-O2','-shared','-fPIC',
                        str(Path(__file__).with_name('spi3_sim.cpp')),'-o',str(lib)],check=True)
        cls.rx = c.CDLL(str(lib))
        cls.rx.exchange_rx.argtypes = [c.c_char_p,c.c_char_p,c.c_uint32,c.c_int]
        cls.rx.exchange_rx.restype = cls.rx.decoded.restype = cls.rx.reset_rx.restype = None
        cls.raw = random.Random(15).randbytes(RAW)

    def setUp(self):
        self.rx.reset_rx()
        self.mode = 1
        self.ms = 0
        self.sender = Sender(self,1,123,0)

    def transfer(self, block):
        self.assertEqual(len(block),BLOCK)
        out = c.create_string_buffer(BLOCK)
        self.rx.exchange_rx(block,out,self.ms,self.mode)
        self.ms += 1
        return out.raw

    def read(self):
        return Reply.parse(self.transfer(packet(123)),self.mode,123)

    def pixels(self):
        buf = c.create_string_buffer(RAW)
        self.rx.decoded(buf)
        return buf.raw

    def chunk(self, seq, off=0, data=None, fmt=0, token=0, digest=None):
        data = self.raw if data is None else data
        self.transfer(packet(123,seq,token,fmt,data,off,zlib.crc32(data) if digest is None else digest))

    def test_round_trip_and_worst_case(self):
        for fmt in CODECS:
            for data in (self.raw,bytes(RAW)):
                wire = self.sender.send(data,fmt)
                self.assertLessEqual(wire, RAW+RAW//255+16)
                expected = data
                if fmt=="indexed":
                    palette = encode(data,fmt)[:512]
                    expected = b''.join(palette[i*2:i*2+2] for i in
                        ((hi&224)|((hi&7)<<2)|(lo>>3&3) for lo,hi in zip(data[::2],data[1::2])))
                self.assertEqual(self.pixels(),expected)
                self.assertFalse(self.rx.pending())
        self.assertEqual(self.read().completed,6)

    def test_duplicate_drop_order_expiry_and_wrap(self):
        self.ms = MASK-25
        self.chunk(MASK)
        self.chunk(MASK)
        self.assertEqual(self.read().status,4)
        self.chunk(MASK,2*PAYLOAD)
        self.assertEqual(self.read().offset,PAYLOAD)
        self.ms += 501
        self.chunk(MASK,PAYLOAD)
        self.assertEqual(self.read().timeouts,1)
        self.sender.sync()
        self.sender.send(self.raw)
        self.assertEqual(self.read().seq,0)
        self.chunk(MASK)
        self.assertEqual(self.read().status,4)
        self.chunk(0)
        self.assertEqual(self.read().completed,1)

    def test_crc_bounds_and_malformed_codec(self):
        bad = bytearray(packet(123,1,data=self.raw))
        bad[43] ^= 1
        self.transfer(bytes(bad))
        self.assertEqual(self.read().crc_errors,1)
        for field,value in ((20,RAW+300),(24,MASK),(32,0),(32,473),(8,987)):
            b = bytearray(packet(123,1,data=self.raw))
            struct.pack_into("<I",b,field,value)
            struct.pack_into("<I",b,508,zlib.crc32(b[:508]))
            self.transfer(bytes(b))
            self.assertEqual(self.read().status,5)
        for i,payload in enumerate((b"\x00\x00\x00",b"\xf0\xff",b"\x10x\x02\x00",b"\x00")):
            self.chunk(i,data=payload,fmt=1)
            self.assertEqual(self.read().status,5)
        for off in range(0,RAW,PAYLOAD):
            self.chunk(4,off,digest=0)
        self.assertEqual(self.read().crc_errors,2)
        self.assertEqual(self.read().completed,0)
        self.sender.sync()
        self.sender.send(self.raw)
        self.assertEqual(self.read().completed,1)

    def test_graphics_and_cancellation(self):
        self.mode = 2
        sender = Sender(self,2,123,0)
        self.chunk(1)
        self.assertEqual(self.read().status,5)
        self.assertIsNone(
            sender.send(self.raw,token=91,cancelled=Mock(side_effect=[False,True]))
        )
        self.assertFalse(self.rx.pending())
        sender.sync()
        sender.send(self.raw,token=92)
        self.assertTrue(self.rx.pending())
        self.chunk(3,token=93)
        self.assertFalse(self.rx.pending())
        self.assertEqual(self.read().completed,1)

    def test_capability_and_ack_integrity(self):
        bridge = Mock()
        bridge.call.return_value = 'SX3:1:512:1:123'
        self.assertEqual(capability(bridge,1),123)
        with self.assertRaises(TransportError):
            capability(bridge,2)
        with self.assertRaises(TransportError):
            Reply.parse(bytes(BLOCK),1,123)
        with patch.object(self,'transfer',return_value=bytes(BLOCK)):
            with self.assertRaises(TransportError):
                self.sender.sync()
        self.sender.sync()
        self.sender.send(self.raw)

    def test_vector_grant(self):
        from app import SURVIVEXApp, Screen
        from wokwi.display_adapter import IncrementalEncoder
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder)/"wp.json"),handheld=True)
            try:
                h = ui.handheld
                h.go(Screen.ATLAS)
                enc = IncrementalEncoder()
                enc.frame(ui)
                self.assertEqual(enc.pending[1],"PLACES")
                enc.acknowledge(1)
                enc.spi3_enabled = True
                for i in (2,3):
                    h.atlas_index = i
                    records = enc.frame(ui)
                    self.assertEqual(enc.pending[1],"ATLAS")
                    self.assertIn('"mode":"FULL"',records[0])
                    enc.acknowledge(i)
                h.back()
                enc.frame(ui)
                self.assertEqual(enc.pending[1],"HOME")
            finally:
                ui.close()

    def test_newest_view_and_release(self):
        from exo_render.atlas_stream import AtlasStream
        from threading import Event
        from types import SimpleNamespace as Obj
        ready, release, sent, closed = Event(), Event(), Event(), Event()
        sites = [dict(lon=n,lat=0) for n in range(3)]
        h = Obj(atlas_sites=sites,atlas_index=0,modal=None,editor=None,overlay=None)
        ui = Obj(handheld=h,current_screen=Obj(name="ATLAS"))
        enc = Obj(pending=None,baseline=("ATLAS",[]),atlas_index=0,session="s",acknowledged=1)
        drawn = []

        def render(lon,*args):
            drawn.append(lon)
            ready.set()
            release.wait(2)
            return self.raw, None

        def send(data,codec,token,cancelled):
            if cancelled():
                raise TransportError("cancelled")
            sent.set()

        with patch("exo_render.atlas_stream.Device") as device, \
             patch("exo_render.atlas_stream.Renderer") as renderer, \
             patch("exo_render.atlas_stream.Sender") as sender:
            device.return_value.close.side_effect = closed.set
            renderer.return_value.__enter__.return_value.render.side_effect = render
            sender.return_value.send.side_effect = send
            stream = AtlasStream(123)
            try:
                stream.update(ui,enc,True)
                self.assertTrue(ready.wait(2))
                for i in (1,2):
                    enc.acknowledged += 1
                    enc.atlas_index = h.atlas_index = i
                    stream.update(ui,enc,True)
                release.set()
                self.assertTrue(sent.wait(2))
                self.assertEqual(drawn,[0,2])
                ui.current_screen.name = "HOME"
                stream.update(ui,enc,True)
                self.assertTrue(closed.wait(2))
                renderer.return_value.__exit__.assert_called_once()
            finally:
                release.set()
                stream.close()
            self.assertFalse(stream.worker.is_alive())
