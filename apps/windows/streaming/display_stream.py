"""Capture the extended desktop for H.264 encoding, with the IDD mapping as fallback."""
from collections import deque
from contextlib import closing as close_iterator
import ctypes as ct
import os
from itertools import groupby
import threading
import time
from pathlib import Path

from h264_encoder import copy_bgra_frame, copy_nv12_frame, send_bgra_stream


def _reader_library(path):
    dll = ct.CDLL(str(path))
    uint = ct.c_uint32
    ptr = ct.POINTER
    dll.OpenFrameReader.argtypes = [ct.c_wchar_p]
    dll.OpenFrameReader.restype = ct.c_void_p
    dll.ReadFrame.argtypes = [ct.c_void_p, uint, ptr(uint), ptr(uint), ptr(uint),
                              ptr(uint), ptr(ct.c_void_p)]
    dll.ReadFrame.restype = ct.c_int
    if hasattr(dll, "ReadEncoderFrame"):
        dll.ReadEncoderFrame.argtypes = dll.ReadFrame.argtypes
        dll.ReadEncoderFrame.restype = ct.c_int
    dll.CloseFrameReader.argtypes = [ct.c_void_p]
    dll.CloseFrameReader.restype = None
    return dll


def bridge_frames(reader_dll, stopped, *, name="ScreenBridge.Display", host_process=None, encoder_frames=False, cursor_active=None):
    path = Path(reader_dll).resolve(strict=True)
    duplicate = path.with_name("CursorFreeCapture.dll" if cursor_active is not None else "ScreenBridgeDuplicationReader.dll")
    automatic = (name == "ScreenBridge.Display" and path.name == "ScreenBridgeFrameReader.dll"
                 and os.environ.get("SCREENBRIDGE_CAPTURE", "auto") == "auto" and duplicate.is_file())
    fallback = _reader_library(path)
    dll = fallback
    if automatic:
        try:
            dll = _reader_library(duplicate)
        except OSError:
            pass
    uint = ct.c_uint32

    preferred = dll
    extended = getattr(preferred, "ScreenBridgeExtended", None) if cursor_active is not None else None
    if extended and not extended():
        dll = fallback

    def open_reader():
        nonlocal dll
        started = time.monotonic()
        deadline = started + 10
        while not stopped.is_set():
            if host_process is not None and host_process.poll() is not None:
                raise RuntimeError("display host exited before reader opened")
            handle = dll.OpenFrameReader(name)
            if handle:
                if cursor_active is not None and dll is not fallback:
                    cursor_active.set()
                return handle
            if automatic and dll is not fallback and time.monotonic() - started >= 3:
                dll = fallback
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError("display reader unavailable")
            stopped.wait(0.1)
        return None

    handle = open_reader()
    if not handle:
        return
    try:
        w, h, stride, size = (uint() for _ in range(4))
        pixels = ct.c_void_p()
        origin = time.perf_counter_ns()
        next_topology_check = 0.0
        while not stopped.is_set():
            if host_process is not None and host_process.poll() is not None:
                raise RuntimeError("display host exited during streaming")
            # A WGC session may remain open and return no frames when its
            # independent desktop disappears. Clone content comes from the IDD.
            if extended and time.monotonic() >= next_topology_check:
                next_topology_check = time.monotonic() + 1
                desired = preferred if extended() else fallback
                if desired is not dll:
                    replacement = desired.OpenFrameReader(name)
                    if replacement:
                        dll.CloseFrameReader(handle)
                        dll, handle = desired, replacement
                        if dll is preferred:
                            cursor_active.set()
                        else:
                            cursor_active.clear()
            read = getattr(dll, "ReadEncoderFrame", dll.ReadFrame) if encoder_frames else dll.ReadFrame
            result = read(handle, 100, ct.byref(w), ct.byref(h), ct.byref(stride),
                                   ct.byref(size), ct.byref(pixels))
            if result == -2 or (result < 0 and automatic and dll is not fallback):
                # Mode changes invalidate duplication. Other failures use the IDD mapping.
                if cursor_active is not None:
                    cursor_active.clear()
                dll.CloseFrameReader(handle)
                handle = None
                if result != -2:
                    dll = fallback
                handle = open_reader()
                if not handle:
                    return
                continue
            if result < 0:
                raise OSError("frame bridge read failed")
            if not result or stopped.is_set():
                continue
            nv12 = result == 2 and encoder_frames
            rows = h.value + h.value // 2 if nv12 else h.value
            row_bytes = w.value if nv12 else w.value * 4
            if not (0 < w.value <= 2800 and 0 < h.value <= 1840 and stride.value >= row_bytes and size.value == stride.value * rows):
                raise ValueError("unexpected capture geometry")
            timestamp_us = (time.perf_counter_ns() - origin) // 1000
            if nv12:
                owned = copy_nv12_frame(w.value, h.value, stride.value, pixels.value)
            elif encoder_frames:
                # ReadFrame owns the native storage only until the next read or close.
                # Copy directly into an owned encoder frame before yielding.
                source = memoryview((ct.c_ubyte * size.value).from_address(pixels.value)).cast("B")
                owned = copy_bgra_frame(w.value, h.value, stride.value, source)
                del source
            else:
                owned = ct.string_at(pixels, size.value)
            yield (w.value, h.value), (timestamp_us, stride.value, owned)
    finally:
        if cursor_active is not None:
            cursor_active.clear()
        if handle:
            dll.CloseFrameReader(handle)


def capture_for_encoding(reader_dll, stopped, *, name, host_process, cursor_active=None):
    # Frames from bridge_frames own their pixels before crossing threads.
    pending = deque(maxlen=2)
    changed = threading.Condition()
    closing = threading.Event()
    finished = False
    error = None

    class CaptureStop:
        def is_set(self):
            return closing.is_set() or stopped.is_set()

        def wait(self, seconds):
            return closing.wait(seconds) or stopped.is_set()

    def produce():
        nonlocal finished, error
        try:
            with close_iterator(bridge_frames(reader_dll, CaptureStop(), name=name, host_process=host_process,
                                              encoder_frames=True, cursor_active=cursor_active)) as frames:
                for frame in frames:
                    with changed:
                        if cursor_active is not None and cursor_active.is_set():
                            # These are raw desktop snapshots. While the encoder
                            # is busy, retain only the freshest pending snapshot.
                            pending.clear()
                        else:
                            changed.wait_for(lambda: len(pending) < pending.maxlen or closing.is_set())
                        if closing.is_set():
                            break
                        pending.append(frame)
                        changed.notify()
        except Exception as exc:
            error = exc
        finally:
            with changed:
                finished = True
                changed.notify()

    thread = threading.Thread(target=produce, name="ScreenBridge capture")
    thread.start()
    try:
        while not stopped.is_set():
            with changed:
                changed.wait_for(lambda: pending or finished)
                if not pending:
                    break
                frame = pending.popleft()
                changed.notify_all()
            yield frame
        if error is not None:
            raise error
    finally:
        with changed:
            closing.set()
            changed.notify_all()
        thread.join()


def send_display(sender, reader_dll, stopped, *, name="ScreenBridge.Display", fps=60, host_process=None, cursor_active=None):
    frames = capture_for_encoding(reader_dll, stopped, name=name, host_process=host_process, cursor_active=cursor_active)
    try:
        count = 0
        for (width, height), group in groupby(frames, key=lambda item: item[0]):
            pictures = (picture for _, picture in group)
            count = send_bgra_stream(sender, pictures, width=width, height=height, fps=fps,
                                     bit_rate=max(8000000, width * height * 5), send_stop=False, start_sequence=count)
        sender.send_stop(count)
    finally:
        frames.close()
