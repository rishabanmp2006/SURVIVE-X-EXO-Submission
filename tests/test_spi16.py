"""Phase 1.6 wire, deferred ownership and adaptive viewport tests."""
import ctypes as c
import os
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import Mock
import zlib

from exo_render import Renderer, ROOT
from exo_render.atlas_stream import Motion
from exo_render.spi3 import (RAW, SMALL_RAW, Device, Reply, Sender, TransportError,
                             capability, encode, packet)


class Wide(unittest.TestCase):
    block = 960

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        lib = Path(folder.name)/"sim.so"
        subprocess.run(["c++","-std=c++17","-DEXO_SPI_BLOCK=960","-O2","-Wall","-Werror",
                        "-shared","-fPIC",str(Path(__file__).with_name("spi3_sim.cpp")),
                        "-o",str(lib)],check=True)
        cls.rx = c.CDLL(str(lib))
        cls.rx.exchange_rx.argtypes = [c.c_char_p,c.c_char_p,c.c_uint32,c.c_int]
        cls.rx.reset_rx.restype = cls.rx.exchange_rx.restype = cls.rx.release_rx.restype = None
        cls.raw = random.Random(16).randbytes(RAW)

    def setUp(self):
        self.rx.reset_rx()
        self.mode = 2
        self.ms = 0
        self.auto = True
        self.sender = Sender(self,self.mode,123,0)

    def transfer(self,b):
        self.assertEqual(len(b),960)
        out = c.create_string_buffer(960)
        self.rx.exchange_rx(b,out,self.ms,self.mode)
        self.ms += 4
        if self.auto and b[4]==0:
            self.rx.complete_rx(self.mode)
        return out.raw

    def test_speeds_and_negotiation(self):
        rpc=Mock()
        rpc.call.return_value="SX3:2:960:2:123"
        self.assertEqual(capability(rpc,2,960),123)
        with self.assertRaises(TransportError):
            capability(rpc,2,512)
        with self.assertRaises(ValueError):
            Device(3,960)
        with self.assertRaises(TransportError):
            Reply.parse(self.transfer(self.sender.poll),2,123,512)
        self.assertTrue(self.sender.last.deferred)
        self.assertEqual(len(self.sender.last.profile),18)

    def test_codec_and_guard(self):
        for codec in ("raw","lz4","indexed"):
            self.sender.send(self.raw,codec,14)
            for x,y in ((0,0),(319,239),(17,221)):
                offset = (y//2*160+x//2)*2
                color = struct.unpack_from("<H",self.raw,offset)[0]
                if codec=="indexed":
                    a,b,d = (color>>13), (color>>8)&7, (color>>3)&3
                    color = ((a*31//7)<<11)|((b*63//7)<<5)|(d*31//3)
                self.assertEqual(self.rx.pixel_rx(x,y,0),color)
        self.assertEqual(self.sender.stats["guard_ns"],0)
        self.assertGreaterEqual(self.sender.stats["polls"],7)
        for codec in ("raw","lz4"):
            with self.assertRaises(ValueError):
                encode(bytes(SMALL_RAW),codec)

    def test_held_palette_survives_replacement(self):
        self.sender.send(bytes(SMALL_RAW),"indexed",1)
        self.assertTrue(self.rx.hold_rx())
        for seq in (2,3):
            data=bytearray(encode(bytes(SMALL_RAW),"indexed"))
            data[:2]=struct.pack("<H",seq)
            for off in range(0,len(data),920):
                self.transfer(packet(123,seq,seq,3,data,off,zlib.crc32(data),960))
            self.assertEqual(self.rx.complete_rx(2),2)
            self.assertEqual(self.rx.pixel_rx(319,239,1),0)
            self.assertEqual(self.rx.pixel_rx(319,239,0),seq)
        self.rx.release_rx()

    def test_small_scaling_and_bounds(self):
        image = b"".join(struct.pack("<H",0xffff if i in (0,121,10799) else 0)
                         for i in range(10800))
        self.sender.send(image,"indexed",7)
        for x,y,val in ((0,0,65535),(2,2,65535),(3,2,0),(3,3,65535),(319,239,65535),(320,1,-1)):
            self.assertEqual(self.rx.pixel_rx(x,y,0),val)
        # A CRC-valid full-sized decompression bomb labeled as small cannot publish.
        data = encode(bytes(RAW),"indexed")
        self.transfer(packet(123,2,7,3,data,0,zlib.crc32(data),960))
        self.assertEqual(self.rx.complete_rx(2),5)
        self.assertFalse(self.rx.pending())

    def test_delayed_completion_and_busy(self):
        self.auto=False
        with self.assertRaises(TransportError):
            self.sender.send(self.raw,"raw",1)
        self.assertFalse(self.rx.pending())
        self.transfer(packet(123,2,2,0,bytes(RAW),0,0,960))
        self.assertEqual(self.rx.complete_rx(2),2)
        self.assertEqual(self.rx.pixel_rx(0,0,0),int.from_bytes(self.raw[:2],"little"))
        self.sender.sync()
        self.auto=True
        self.sender.send(self.raw,"indexed",2)
        self.assertEqual(self.sender.last.completed,2)
        self.assertEqual(self.sender.last.gaps,1)

    def test_motion_hysteresis(self):
        m = Motion()
        m.observe((0,0),1)
        m.observe((10,0),1.1)
        m.cost=.05
        self.assertFalse(m.small(1.2,15))
        m.cost=.08
        self.assertTrue(m.small(1.2,15))
        m.observe((10,0),1.35)
        self.assertFalse(m.small(1.5,15))

    @unittest.skipUnless(os.getenv("EXO_TEST_GL") or (ROOT/"exo_render/libexo_gl.so").exists(),"native")
    def test_native_viewport(self):
        with Renderer(library=os.getenv("EXO_TEST_GL")) as r:
            original = r.render()[0]
            small = r.render(size=(120,90))[0]
            self.assertEqual(len(small),SMALL_RAW)
            self.assertGreater(len(set(small)),20)
            self.assertEqual(r.render()[0],original)
            with self.assertRaises(ValueError):
                r.render(size=(160,121))
