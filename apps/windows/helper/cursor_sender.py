"""Send Windows cursor shapes and positions on the existing ordered USB channel."""
import ctypes as ct
import struct


class Sample(ct.Structure):
    _fields_ = [(k, ct.c_int32) for k in ("x", "y", "width", "height")] + [("icon", ct.c_void_p)]


class CursorSender:
    def __init__(self, path):
        self.dll = ct.CDLL(str(path))
        self.dll.ReadScreenCursor.argtypes = [ct.POINTER(Sample)]
        uint_ptr = ct.POINTER(ct.c_uint)
        self.dll.CursorBitmap.argtypes = [ct.c_void_p, ct.c_void_p, uint_ptr, uint_ptr, uint_ptr, uint_ptr]
        self.last = None
        self.icon = None

    def update(self, sender, enabled):
        s = Sample()
        if not enabled or not self.dll.ReadScreenCursor(ct.byref(s)):
            if self.last is not None:
                sender.send_cursor(b"SBCU\x00")
            self.last = None
            return
        position = (s.x, s.y, s.width, s.height)
        if self.icon != s.icon:
            values = [ct.c_uint() for _ in range(4)]
            rgba = ct.create_string_buffer(96*96*4)
            if not self.dll.CursorBitmap(s.icon, rgba, *(ct.byref(v) for v in values)):
                return
            w, h, hx, hy = (v.value for v in values)
            sender.send_cursor(b"SBCU\x02" + struct.pack("<4H", w, h, hx, hy) + rgba.raw[:w*h*4])
            self.icon = s.icon
            self.last = None
        if position != self.last:
            sender.send_cursor(b"SBCU\x01" + struct.pack("<4H", *position))
            self.last = position
