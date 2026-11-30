"""Verify native shared-memory capture through NVENC and the wire decoder."""
import argparse
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import av
from validate_h264 import MemoryTransport, VideoSender, FrameReader, AccessAssembler
from display_stream import send_display


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_dir", type=Path)
    args = parser.parse_args()
    scope = "Local\\ScreenBridge.Test." + uuid.uuid4().hex
    stopped = threading.Event()
    transport = MemoryTransport()
    with subprocess.Popen([args.build_dir / "frame_stream_publisher.exe", scope],
                          text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        def publish(level):
            process.stdin.write(f"{level}\n")
            process.stdin.flush()
            assert process.stdout.readline().strip() == "published"

        class Sender(VideoSender):
            def send_access_unit(self, index, pts, key, payload):
                super().send_access_unit(index, pts, key, payload)
                if index == 0:
                    publish(210)
                elif index == 1:
                    stopped.set()

        watchdog = threading.Timer(12, stopped.set)
        try:
            publish(30)
            watchdog.start()
            send_display(Sender(transport), args.build_dir / "ScreenBridgeFrameReader.dll", stopped, name=scope)
        finally:
            watchdog.cancel()
            process.stdin.close()
            process.wait(timeout=5)

    transport.seek(0)
    reader = FrameReader(lambda n, timeout: transport.read(n))
    assembler = AccessAssembler(2 * 1024 * 1024)
    decoder = av.CodecContext.create("h264", "r")
    frames, timestamps = [], []
    while True:
        _, payload = reader.read_frame(1000)
        message = assembler.push(payload)
        if message is None:
            continue
        if message.kind == "stop":
            assert message.access_unit == 2
            break
        if message.kind == "frame":
            timestamps.append(message.timestamp_us)
            frames.extend(decoder.decode(av.Packet(message.payload)))
    frames.extend(decoder.decode(None))
    assert len(frames) == 2 and timestamps[1] > timestamps[0]
    assert all((f.width, f.height) == (1920, 1080) for f in frames)
    luma = [memoryview(f.planes[0])[0] for f in frames]
    assert luma[0] < 100 < luma[1]
    print(f"decoded={len(frames)} size=1920x1080 luma={luma} stop_access_unit=2")


if __name__ == "__main__":
    main()
