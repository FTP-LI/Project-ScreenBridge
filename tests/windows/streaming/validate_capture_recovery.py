"""Verify DXGI access-loss recovery and fallback without ending the encoder stream."""
import ctypes as ct
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows/streaming"))
from display_stream import bridge_frames


class Reader:
    def __init__(self, results):
        self.results = iter(results)
        self.opened = []
        self.closed = []
        self.pixel = ct.create_string_buffer(bytes([1, 2, 3, 255]))

    def OpenFrameReader(self, name):
        handle = len(self.opened) + 1
        self.opened.append(handle)
        return handle

    def CloseFrameReader(self, handle):
        self.closed.append(handle)

    def ReadFrame(self, handle, timeout, width, height, stride, size, pixels):
        result = next(self.results)
        if result == 1:
            for dest, value in zip((width, height, stride, size), (1, 1, 4, 4)):
                ct.cast(dest, ct.POINTER(ct.c_uint))[0] = value
            ct.cast(pixels, ct.POINTER(ct.c_void_p))[0] = ct.addressof(self.pixel)
        return result


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        bridge = Path(tmp) / "ScreenBridgeFrameReader.dll"
        bridge.touch()
        bridge.with_name("ScreenBridgeDuplicationReader.dll").touch()
        shared = Reader([1])
        duplicate = Reader([1, -2, -3])
        with patch.dict("os.environ", SCREENBRIDGE_CAPTURE="auto"), patch(
            "display_stream._reader_library", side_effect=[shared, duplicate]
        ):
            frames = bridge_frames(bridge, threading.Event())
            a = next(frames)
            b = next(frames)
            frames.close()
        assert a[0] == b[0] == (1, 1)
        assert b[1][0] >= a[1][0] and a[1][2] == b[1][2] == bytes([1, 2, 3, 255])
        assert duplicate.opened == duplicate.closed == [1, 2]
        assert shared.opened == shared.closed == [1]
        print("retained stream after access loss and shared-reader fallback")
        bridge.with_name("CursorFreeCapture.dll").touch()
        shared = Reader([1])
        capture = Reader([1, 1])
        # Initial open, then independent, cloned and independent again.
        topology = iter([True, True, False, True])
        capture.ScreenBridgeExtended = lambda: next(topology)
        active = threading.Event()
        with patch.dict("os.environ", SCREENBRIDGE_CAPTURE="auto"), patch(
            "display_stream._reader_library", side_effect=[shared, capture]
        ), patch("display_stream.time.monotonic", side_effect=range(32)):
            frames = bridge_frames(bridge, threading.Event(), cursor_active=active)
            for independent in (True, False, True):
                assert next(frames)[0] == (1, 1)
                assert active.is_set() == independent
            frames.close()
        assert capture.opened == capture.closed == [1, 2]
        assert shared.opened == shared.closed == [1]
        assert not active.is_set()
        print("switched between independent capture and cloned IDD frames without restarting")
