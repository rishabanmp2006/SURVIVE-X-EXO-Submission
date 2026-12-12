"""Single-owner, on-demand EGL viewport. No worker or queued frames."""
import ctypes as c
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class View(c.Structure):
    _fields_ = [(name, c.c_float) for name in
                ("east", "latitude", "zoom", "sun_east", "site_east", "site_latitude")]


class Flight(c.Structure):
    _fields_ = [(name, c.c_float) for name in
                ("x", "altitude", "vx", "angle", "throttle", "zone")] + [("cockpit",c.c_int32)]


class Timing(c.Structure):
    _fields_ = [(name, c.c_double) for name in ("draw_ms", "read_ms", "pack_ms")]


def texture(path, size=524288):
    with Path(path).open("rb") as stream:
        data = stream.read(size+1)
    if len(data) != size:
        raise ValueError("Unexpected ATLAS texture size")
    return data


class Renderer:
    def __init__(self, width=160, height=120, *, library=None, body="moon"):
        if not all(type(n) is int and 1 <= n <= 1024 for n in (width, height)):
            raise ValueError("Invalid viewport")
        self.size = width,height
        self.owner = threading.get_ident()
        self.buffer = (c.c_uint16 * (width * height))()
        lib = self.lib = c.CDLL(str(library or Path(__file__).with_name("libexo_gl.so")))
        lib.exo_open.argtypes = [c.c_int, c.c_int, c.c_char_p, c.c_size_t, c.c_char_p, c.c_char_p]
        lib.exo_open.restype = c.c_void_p
        lib.exo_frame.argtypes = [c.c_void_p, View, c.POINTER(c.c_uint16), c.c_size_t, c.POINTER(Timing)]
        lib.exo_frame.restype = c.c_int
        if hasattr(lib, "exo_frame_size"):
            lib.exo_frame_size.argtypes = [c.c_void_p, c.c_int, c.c_int, *lib.exo_frame.argtypes[1:]]
            lib.exo_frame_size.restype = c.c_int
        lib.exo_close.argtypes = [c.c_void_p]
        lib.exo_close.restype = None
        lib.exo_error.argtypes = []
        lib.exo_error.restype = c.c_char_p
        self.flight = body=="odyssey"
        if self.flight:
            from .lunar_terrain import pack
            lib.exo_open_flight.argtypes = [c.c_int,c.c_int,c.c_char_p,c.c_size_t,
                                           c.POINTER(c.c_float),c.c_size_t]
            lib.exo_open_flight.restype = c.c_void_p
            lib.exo_flight_frame.argtypes = [c.c_void_p,c.c_int,c.c_int,Flight,
                                             c.POINTER(c.c_uint16),c.c_size_t,c.POINTER(Timing)]
            lib.exo_flight_frame.restype = c.c_int
            data = texture(ROOT / "data/lunar/lroc-1024.gray")
            heights = (c.c_float * (129*129)).from_buffer_copy(pack())
            self.handle = lib.exo_open_flight(width,height,data,len(data),heights,len(heights))
            if not self.handle:
                raise RuntimeError(lib.exo_error().decode())
            return
        if body == "moon":
            data = texture(ROOT / "data/lunar/lroc-1024.gray")
        else:
            from exo_planets import BODIES
            data = texture(ROOT / BODIES[body].texture, 512*256*3)
        shaders = ROOT / "mission_control"
        self.handle = lib.exo_open(width, height, data, len(data),
                                   (shaders / "atlas.vert").read_bytes(),
                                   (shaders / ("atlas.frag" if body=="moon" else "planet.frag")).read_bytes())
        if not self.handle:
            raise RuntimeError(lib.exo_error().decode())

    def _check_thread(self):
        if threading.get_ident() != self.owner:
            raise RuntimeError("Use the EGL owner thread")

    def render(self, east=0, latitude=0, zoom=.9, sun_east=35, site_east=0, site_latitude=0, *, size=None):
        self._check_thread()
        timing = Timing()
        view = View(east, latitude, zoom, sun_east, site_east, site_latitude)
        if size is not None:
            w,h = size
            if not all(type(n) is int and 0<n<=cap for n,cap in zip((w,h),self.size)):
                raise ValueError("Viewport exceeds pbuffer")
            if not self.lib.exo_frame_size(self.handle,w,h,view,self.buffer,len(self.buffer),c.byref(timing)):
                raise RuntimeError(self.lib.exo_error().decode())
            return c.string_at(self.buffer,w*h*2), timing
        if not self.lib.exo_frame(self.handle, view, self.buffer, len(self.buffer), c.byref(timing)):
            raise RuntimeError(self.lib.exo_error().decode())
        return bytes(self.buffer), timing

    def render_flight(self, state, *, size=None):
        self._check_thread()
        if not self.flight:
            raise RuntimeError("Expected an ODYSSEY renderer")
        w,h = size or self.size
        if not all(type(n) is int and 0<n<=cap for n,cap in zip((w,h),self.size)):
            raise ValueError("Viewport exceeds pbuffer")
        timing = Timing()
        if not self.lib.exo_flight_frame(self.handle,w,h,Flight(*state),
                                         self.buffer,len(self.buffer),c.byref(timing)):
            raise RuntimeError(self.lib.exo_error().decode())
        return c.string_at(self.buffer,w*h*2),timing

    def close(self):
        self._check_thread()
        if self.handle:
            self.lib.exo_close(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
