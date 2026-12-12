"""UNO Q SPI3 v1/v2. Fixed, little-endian blocks. No device access on import."""
import ctypes as c
import ctypes.util
from dataclasses import dataclass
import fcntl
from functools import lru_cache
import os
from pathlib import Path
import struct
import time
import zlib

BLOCK, RAW, PAYLOAD = 512, 38400, 472
HEADER = struct.Struct("<4sBBBB7I")
ACK = struct.Struct("<4sBBBB8I")
MASK = 0xffffffff
CODECS = ("raw", "lz4", "indexed")
SPEEDS = (1, 2)
SMALL_RAW = 120*90*2
VERSIONS = {512: 1, 960: 2}
STAGES = ("driver_wait", "rearm", "chunk_crc", "frame_crc", "decode", "ack_prep")
PALETTE = struct.pack("<256H", *(((i>>5)*31//7)<<11 | (((i>>2)&7)*63//7)<<5 |
                                 (i&3)*31//3 for i in range(256)))
HIGH = bytes((v&224)|((v&7)<<2) for v in range(256))
LOW = bytes((v>>3)&3 for v in range(256))


class TransportError(Exception):
    pass


@lru_cache(maxsize=1)
def compressor():
    name = ctypes.util.find_library("lz4")
    if not name:
        raise TransportError("liblz4 unavailable")
    fn = c.CDLL(name).LZ4_compress_default
    fn.argtypes = [c.c_char_p, c.c_char_p, c.c_int, c.c_int]
    fn.restype = c.c_int
    return fn


def compress(data):
    cap = len(data) + len(data)//255 + 16
    output = c.create_string_buffer(cap)
    n = compressor()(data, output, len(data), cap)
    if not 0 < n <= cap:
        raise TransportError("LZ4 compression failed")
    return output.raw[:n]


def encode(raw, codec):
    if codec not in CODECS or (len(raw)!=RAW and not (codec=="indexed" and len(raw)==SMALL_RAW)):
        raise ValueError("invalid RGB565 size or codec")
    if codec == "raw":
        return raw
    if codec == "lz4":
        return compress(raw)
    # RGB332 retains the amber marker. Palette entries are little-endian RGB565.
    high = int.from_bytes(raw[1::2].translate(HIGH),"little")
    low = int.from_bytes(raw[::2].translate(LOW),"little")
    return PALETTE + compress((high|low).to_bytes(len(raw)//2,"little"))


def packet(key, seq=0, token=0, fmt=0, data=b"", offset=0, digest=0, block=BLOCK):
    part = data[offset:offset+block-40]
    magic = b"SX3"+bytes([VERSIONS[block]])
    header = HEADER.pack(magic, bool(data), fmt, 0, 0, key, seq, token,
                         len(data), offset, digest, len(part))
    body = (header+part).ljust(block-4, b"\0")
    return body + struct.pack("<I", zlib.crc32(body))


@dataclass(frozen=True)
class Reply:
    status: int
    mode: int
    seen: int
    active: int
    key: int
    seq: int
    offset: int
    completed: int
    crc_errors: int
    gaps: int
    timeouts: int
    faults: int

    deferred: bool = False
    profile: tuple = ()
    painting: bool = False
    present_completed: int = 0
    present_us: int = 0
    present_peak_us: int = 0
    spi2_peak_us: int = 0
    presented_seq: int = 0
    discarded: int = 0

    @classmethod
    def parse(cls, block, mode, key, size=BLOCK):
        if (len(block)!=size or block[:4]!=b"SA3"+bytes([VERSIONS[size]]) or
                zlib.crc32(block[:-4]) != struct.unpack_from("<I",block,size-4)[0]):
            raise TransportError("invalid MISO framing or CRC")
        extended = block[40:44]==b"PR16"
        if extended:
            wire,defer = struct.unpack_from("<II",block,44)
            if wire!=size or defer not in (0,1):
                raise TransportError("inconsistent SPI profile")
        elif size!=512:
            raise TransportError("missing SPI3 v2 profile")
        profile = struct.unpack_from("<18I",block,52) if extended else ()
        pd = ()
        if extended and size >= 160 and block[124:128] == b"PD17":
            pd = struct.unpack_from("<7I", block, 128)
        elif extended and size >= 152 and block[124:128] == b"PD17":
            pd = struct.unpack_from("<5I", block, 128) + (0, 0)
        reply = cls(*ACK.unpack_from(block)[1:], bool(extended and defer), profile,
                    bool(pd[0]) if pd else False,
                    pd[1] if pd else 0, pd[2] if pd else 0,
                    pd[3] if pd else 0, pd[4] if pd else 0,
                    pd[5] if pd else 0, pd[6] if pd else 0)
        if reply.key!=key or reply.mode!=mode:
            raise TransportError("MCU session or capability changed")
        return reply


def capability(bridge, mode, block=BLOCK, timeout=3.0):
    deadline = time.monotonic()+timeout
    last_exc = None
    while time.monotonic()<deadline:
        try:
            value = bridge.call("sx_spi3", timeout=.35)
        except Exception as exc:
            msg = str(exc).lower()
            if isinstance(exc, TimeoutError) or "not available" in msg or "timeout" in msg or "unavailable" in msg:
                last_exc = exc
                time.sleep(.05)
                continue
            raise
        if value == "WAIT":
            time.sleep(.05)
            continue
        prefix = f"SX3:{VERSIONS[block]}:{block}:{mode}:"
        if isinstance(value,str) and value.startswith(prefix):
            key = int(value[len(prefix):])
            if 0 < key <= MASK:
                return key
        raise TransportError("MCU SPI3 mode mismatch")
    if last_exc is not None:
        raise TransportError(f"MCU SPI3 unavailable: {last_exc}")
    raise TransportError("MCU not ready")


class Device:
    """Linux arm64 spidev ABI. One ioctl and one CS assertion per block."""
    def __init__(self, mhz, block=BLOCK):
        if block not in VERSIONS:
            raise ValueError("unsupported block")
        self.block = block
        self.ioctl_ns = 0
        if mhz not in SPEEDS:
            raise ValueError("unsupported clock")
        node = Path("/sys/class/spidev/spidev0.0/device/of_node/compatible")
        if b"arduino,unoq-mcu" not in node.read_bytes().split(b"\0"):
            raise TransportError("unexpected SPI device")
        self.fd = os.open("/dev/spidev0.0", os.O_RDWR | os.O_CLOEXEC)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Read mode only. Do not change another client's device settings.
            mode = bytearray(4)
            fcntl.ioctl(self.fd, 0x80046b05, mode)
            if any(mode):
                raise TransportError("SPI mode 0 required")
            self.tx = c.create_string_buffer(self.block)
            self.rx = c.create_string_buffer(self.block)
            self.request = bytearray(struct.pack("=QQIIH6B", c.addressof(self.tx),
                c.addressof(self.rx), self.block, mhz*1000000, 0, 8, 0, 0, 0, 0, 0))
        except BaseException:
            self.close()
            raise

    def transfer(self, block):
        if len(block)!=self.block:
            raise ValueError("SPI3 block size")
        self.tx.raw = block
        start = time.perf_counter_ns()
        count = fcntl.ioctl(self.fd, 0x40206b00, self.request)
        self.ioctl_ns += time.perf_counter_ns()-start
        if count!=self.block:
            raise TransportError("short SPI transaction")
        return self.rx.raw

    def close(self):
        os.close(self.fd)


class Sender:
    """One packet of feedback latency. Abandon a failed frame and resync by poll."""
    def __init__(self, device, mode, key, gap_us=2000):
        if not 0 <= gap_us <= 20000 or mode not in (1,2) or not 0 < key <= MASK:
            raise ValueError("invalid transport configuration")
        self.device, self.key, self.mode = device, key, mode
        self.gap = gap_us/1e6
        self.block = getattr(device,"block",BLOCK)
        if isinstance(device,Device) and gap_us<2000:
            raise ValueError("hardware requires at least 2000 us")
        self.poll = packet(key,block=self.block)
        self.stats = dict(transactions=0,polls=0,poll_ns=0,gap_ns=0,guard_ns=0,ack_ns=0,
                          encode_ns=0,commit_wait_ns=0,present_wait_ns=0)
        self._sent_seq = 0
        self._confirmed_seq = 0
        self.poll_commit = True
        self.last_present_s = 0.0
        self.last = self.sync()

    @property
    def sent_seq(self):
        return self._sent_seq

    def exchange(self, block):
        started = time.perf_counter_ns()
        if self.gap:
            time.sleep(self.gap)
        self.stats["gap_ns"] += time.perf_counter_ns()-started
        data = self.device.transfer(block)
        received = time.perf_counter_ns()
        reply = Reply.parse(data, self.mode, self.key, self.block)
        done = time.perf_counter_ns()
        self.stats["transactions"] += 1
        self.stats["ack_ns"] += done-received
        if block is self.poll:
            self.stats["polls"] += 1
            self.stats["poll_ns"] += done-started
        return reply

    def sync(self):
        for _ in range(4):
            try:
                self.last = self.exchange(self.poll)
                return self.last
            except TransportError:
                time.sleep(.01)
        raise TransportError("SPI3 readiness timeout")

    def send(self, raw, codec="raw", token=0, cancelled=lambda: False):
        if bool(token)!=(self.mode==2):
            raise ValueError("wrong viewport grant")
        small = len(raw)==SMALL_RAW
        if small and self.block!=960:
            raise ValueError("adaptive frames require v2")
        start = time.perf_counter_ns()
        data = encode(raw,codec)
        self.stats["encode_ns"] += time.perf_counter_ns()-start
        fmt = 3 if small else CODECS.index(codec)
        seq = (max(self.last.seq, self._sent_seq)+1)&MASK
        checksum = zlib.crc32(data)
        deadline = time.monotonic()+3
        for offset in range(0,len(data),self.block-40):
            if cancelled():
                return None
            if time.monotonic()>deadline:
                raise TransportError("superseded or expired")
            reply = self.exchange(packet(self.key,seq,token,fmt,data,offset,checksum,self.block))
            self._sent_seq = seq
            if offset and (reply.status!=1 or reply.seq!=seq or reply.offset!=offset):
                raise TransportError(f"chunk rejected at {offset}: {reply}")
            if not self.poll_commit:
                self.last = reply
                if reply.present_us:
                    self.last_present_s = reply.present_us / 1e6
        if not self.poll_commit:
            return len(data)
        # Full-duplex MISO reports the preceding transfer. A deferred worker
        # may complete while a BUSY response is already armed.
        start = time.perf_counter_ns()
        if not self.last.deferred:
            time.sleep(.012)
            self.stats["guard_ns"] += time.perf_counter_ns()-start
        for _ in range(12):
            ack = self.exchange(self.poll)
            if ack.status!=7 or ack.seq!=seq or not ack.deferred:
                break
            if time.monotonic()>deadline:
                raise TransportError("commit deadline exceeded")
        self.stats["commit_wait_ns"] += time.perf_counter_ns()-start
        if (ack.status!=2 or ack.seq!=seq or ack.offset!=len(data) or
                ack.completed!=(self.last.completed+1)&MASK):
            raise TransportError(f"missing commit: {ack}")
        self.last = ack
        self._sent_seq = ack.seq
        if ack.present_us:
            self.last_present_s = ack.present_us / 1e6
        return len(data)

    def wait_presented(self, seq, wake_event=None, is_presented=None, cancelled=None):
        """Wait for confirmed physical presentation of seq without unsafe SPI3 overlap."""
        started = time.perf_counter_ns()
        if (is_presented and is_presented(seq)) or (self.poll_commit and self.last.presented_seq == seq):
            self._confirmed_seq = max(self._confirmed_seq, seq)
            return self.last
        expected_s = max(0.06, self.last_present_s or 0.35)
        deadline_s = max(0.80, min(2.50, expected_s * 2.8))
        if not self.poll_commit:
            deadline_s = max(1.00, deadline_s)
        deadline = time.monotonic() + deadline_s

        if not self.poll_commit and wake_event is not None and is_presented is not None:
            # Coordinated RouterBridge mode: stay completely silent on SPI3 during SPI2 scanout.
            while time.monotonic() < deadline:
                if is_presented(seq):
                    self._confirmed_seq = max(self._confirmed_seq, seq)
                    self.stats["present_wait_ns"] += time.perf_counter_ns() - started
                    return self.last
                if cancelled and cancelled():
                    return None
                wake_event.wait(min(0.05, max(0.0, deadline - time.monotonic())))
                wake_event.clear()
            # Deadline expired without atlas_done: SPI2 is idle or frame failed decode.
            # Flush 1-tx MISO pipeline (2 polls) to read current live MCU state.
            reply = self.last
            for _ in range(2):
                reply = self.exchange(self.poll)
                self.last = reply
                if reply.present_us:
                    self.last_present_s = reply.present_us / 1e6
            if reply.presented_seq == seq and not reply.painting:
                self._confirmed_seq = max(self._confirmed_seq, seq)
                self.stats["present_wait_ns"] += time.perf_counter_ns() - started
                return reply
            raise TransportError(f"presentation timeout for seq {seq}")

        # Sleep/wait silently during expected SPI2 scanout so SPI3 ISRs do not collide.
        if wake_event is not None:
            quiet_until = min(deadline, time.monotonic() + expected_s * 1.15)
            while time.monotonic() < quiet_until:
                if is_presented and is_presented(seq):
                    self._confirmed_seq = max(self._confirmed_seq, seq)
                    self.stats["present_wait_ns"] += time.perf_counter_ns() - started
                    return self.last
                if cancelled and cancelled():
                    return None
                wake_event.wait(min(0.05, max(0.0, quiet_until - time.monotonic())))
                wake_event.clear()

        while time.monotonic() < deadline:
            if is_presented and is_presented(seq):
                self._confirmed_seq = max(self._confirmed_seq, seq)
                self.stats["present_wait_ns"] += time.perf_counter_ns() - started
                return self.last
            if cancelled and cancelled():
                return None
            reply = self.exchange(self.poll)
            self.last = reply
            if reply.present_us:
                self.last_present_s = reply.present_us / 1e6
            if reply.presented_seq == seq and not reply.painting:
                self._confirmed_seq = max(self._confirmed_seq, seq)
                self.stats["present_wait_ns"] += time.perf_counter_ns() - started
                return reply
            if wake_event is not None:
                wake_event.wait(0.05)
                wake_event.clear()
            else:
                time.sleep(0.05)
        raise TransportError(f"presentation timeout for seq {seq}")

    def wait_idle(self, deadline_s=0.60):
        """Wait boundedly while MCU is painting SPI2; raise on timeout."""
        if not self.poll_commit and self._sent_seq and self._confirmed_seq >= self._sent_seq:
            return
        if not self.last.painting:
            return
        deadline = time.monotonic() + deadline_s
        while self.last.painting and time.monotonic() < deadline:
            time.sleep(0.02)
            self.last = self.exchange(self.poll)
        if self.last.painting:
            raise TransportError("SPI2 presentation still active after deadline")
