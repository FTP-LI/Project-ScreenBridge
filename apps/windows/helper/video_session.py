"""Keep capture and NVENC allocations scoped to one paired display session."""
import os
import subprocess
import sys
from pathlib import Path


def _streaming_path():
    path = str(Path(__file__).resolve().parents[1] / "streaming")
    if path not in sys.path:
        sys.path.insert(0, path)


class _PipeSender:
    def __init__(self, channel):
        self.channel = channel

    def send_capability(self, width, height, fps):
        self.channel.send(("capability", (width, height, fps)))

    def send_access_unit(self, sequence, pts, keyframe, payload):
        self.channel.send(("frame", (sequence, pts, keyframe, payload)))

    def send_stop(self, sequence):
        self.channel.send(("stop", (sequence,)))


def _encode_session(reader, channel, cancelled, *, name="ScreenBridge.Display", cursor_active=None):
    from multiprocessing import parent_process

    _streaming_path()
    from display_stream import send_display

    parent = parent_process()

    class SessionStop:
        def is_set(self):
            return cancelled.is_set() or not parent.is_alive()

        def wait(self, seconds):
            return cancelled.wait(seconds) or not parent.is_alive()

    try:
        send_display(_PipeSender(channel), reader, SessionStop(), name=name, cursor_active=cursor_active)
    except (BrokenPipeError, EOFError):
        if not cancelled.is_set() and parent.is_alive():
            raise
    finally:
        channel.close()


def create_video_session(components_dir):
    components = Path(components_dir).resolve(strict=True)
    host = (components / "ScreenBridgeIddHost.exe").resolve(strict=True)
    reader_name = ("ScreenBridgeDuplicationReader.dll" if os.environ.get("SCREENBRIDGE_CAPTURE") == "duplication"
                   else "ScreenBridgeFrameReader.dll")
    reader = (components / reader_name).resolve(strict=True)

    def stream_session(transport, stopped, keyframe_sent):
        import multiprocessing

        _streaming_path()
        from video_sender import VideoSender

        sender = VideoSender(transport)
        ctx = multiprocessing.get_context("spawn")
        # Only compressed access units cross the private pipe. The parent retains
        # sole ownership of the USB session and its stop/reconnect ordering.
        with subprocess.Popen([str(host), "--client"], stdin=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW) as display:
            try:
                cancelled = ctx.Event()
                cursor = None
                cursor_active = None
                cursor_lib = components / "CursorFreeCapture.dll"
                if getattr(transport, "separate_cursor", False) and cursor_lib.is_file():
                    from cursor_sender import CursorSender
                    cursor = CursorSender(cursor_lib)
                    cursor_active = ctx.Event()
                receive, transmit = ctx.Pipe(duplex=False)
                with receive, transmit:
                    encoder = ctx.Process(target=_encode_session, args=(reader, transmit, cancelled), kwargs={"cursor_active": cursor_active}, daemon=True)
                    encoder.start()
                    try:
                        transmit.close()
                        while not stopped.is_set():
                            if display.poll() is not None:
                                raise RuntimeError("display host exited during capture")
                            if cursor:
                                cursor.update(sender, cursor_active.is_set())
                            if not receive.poll(0.008 if cursor else 0.1):
                                continue
                            kind, args = receive.recv()
                            if stopped.is_set():
                                break
                            if kind == "frame":
                                sender.send_access_unit(*args)
                                if args[2]:
                                    keyframe_sent()
                            elif kind == "capability":
                                sender.send_capability(*args)
                            elif kind == "stop":
                                sender.send_stop(*args)
                                break
                    finally:
                        cancelled.set()
                        receive.close()
                        encoder.join(1)
                        if encoder.is_alive():
                            encoder.terminate()
                            encoder.join()
                        encoder.close()
            finally:
                display.stdin.close()
                try:
                    display.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    display.kill()
                    display.wait()
    return stream_session
