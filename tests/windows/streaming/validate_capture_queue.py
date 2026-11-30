"""Validate ordered delivery, early close and capture errors across the encoder queue."""
from pathlib import Path
import sys
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows/streaming"))
from display_stream import capture_for_encoding


def stream():
    return capture_for_encoding(None, threading.Event(), name="test", host_process=None)


def check_early_close():
    released = threading.Event()
    full = threading.Event()
    def frames(*args, **kwargs):
        try:
            for i in range(10):
                if i == 3:
                    full.set()
                yield i
        finally:
            released.set()
    with patch("display_stream.bridge_frames", frames):
        it = stream()
        assert next(it) == 0 and full.wait(2)
        it.close()
        assert released.is_set()


def check_error():
    def frames(*args, **kwargs):
        yield 0
        raise OSError("capture lost")
    with patch("display_stream.bridge_frames", frames):
        it = stream()
        assert next(it) == 0
        try:
            next(it)
        except OSError as exc:
            assert str(exc) == "capture lost"
        else:
            raise AssertionError("capture error missing")


def check_freshest_desktop():
    first_consumed = threading.Event()
    finished = threading.Event()
    active = threading.Event()
    active.set()
    def frames(*args, **kwargs):
        yield 0
        assert first_consumed.wait(2)
        yield 1
        yield 2
        finished.set()
    with patch("display_stream.bridge_frames", frames):
        it = capture_for_encoding(None, threading.Event(), name="test",
                                  host_process=None, cursor_active=active)
        assert next(it) == 0
        first_consumed.set()
        assert finished.wait(2)
        assert list(it) == [2]


if __name__ == "__main__":
    check_early_close()
    check_error()
    check_freshest_desktop()
    print("capture producer joined on early close; error delivered after queued frame")
