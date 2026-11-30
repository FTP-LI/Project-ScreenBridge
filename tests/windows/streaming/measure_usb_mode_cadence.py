"""Measure the paired USB and decoder path with a repeatable pre-encoded 60 Hz motion clip."""
import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import av

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "apps/windows/helper"), str(ROOT / "apps/windows/streaming")]
from main import acquire_listener_slot, create_runtime
from h264_encoder import send_bgra_stream
from video_sender import VideoSender


def make_clip(width, height):
    graph = av.filter.Graph()
    source = graph.add("testsrc2", f"size={width}x{height}:rate=60")
    sink = graph.add("buffersink")
    source.link_to(sink)
    graph.configure()
    packets = []

    class Clip:
        def send_capability(self, w, h, rate):
            assert (w, h, rate) == (width, height, 60)

        def send_access_unit(self, index, pts, key, payload):
            packets.append((key, payload))

    pictures = ((i * 1000000 // 60, width * 4, sink.pull().reformat(format="bgra")) for i in range(120))
    send_bgra_stream(Clip(), pictures, width=width, height=height, fps=60,
                     bit_rate=max(8000000, width * height * 5), send_stop=False)
    assert len(packets) == 120 and packets[0][0]
    return packets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("components", type=Path)
    parser.add_argument("hdc", type=Path)
    parser.add_argument("target")
    parser.add_argument("prefix", type=Path)
    args = parser.parse_args()
    if not acquire_listener_slot():
        raise RuntimeError("existing USB listener is active")
    runtime = create_runtime(components_dir=args.components)
    finished = threading.Event()
    errors = []
    rows = []

    def stream(transport, stopped, keyframe_sent):
        sender = VideoSender(transport)
        sequence = 0
        clock = time.perf_counter
        origin = clock()
        try:
            for width, height in ((1400, 920), (2100, 1380), (2800, 1840)):
                clip = make_clip(width, height)
                sender.send_capability(width, height, 60)
                start = clock()
                deadline = start
                frames = total_bytes = 0
                sampler = None
                try:
                    while clock() - start < 39:
                        if stopped.wait(max(0, deadline - clock())):
                            raise RuntimeError("USB session interrupted")
                        key, payload = clip[frames % len(clip)]
                        sender.send_access_unit(sequence, int((clock() - origin) * 1e6), key, payload)
                        if key:
                            keyframe_sent()
                        sequence += 1
                        frames += 1
                        total_bytes += len(payload)
                        deadline = max(deadline + 1/60, clock())
                        if sampler is None and clock() - start >= 2:
                            surface = str(args.prefix) + f"-{width}x{height}-surface.json"
                            sampler = subprocess.Popen([sys.executable, str(ROOT/"tests/harmony/sample_surface_timing.py"),
                                                        "--hdc", str(args.hdc), "--target", args.target, "--output", surface])
                    elapsed = clock() - start
                    if sampler.poll() != 0:
                        raise RuntimeError("30-second surface sample did not finish within the mode")
                finally:
                    if sampler is not None and sampler.poll() is None:
                        sampler.terminate()
                        sampler.wait()
                rows.append(dict(width=width, height=height, frames=frames, elapsed_s=elapsed,
                                 encoded_payload_bytes=total_bytes, sent_per_second=frames/elapsed))
            sender.send_stop(sequence)
        except Exception as exc:
            errors.append(str(exc))
        finally:
            finished.set()

    runtime._stream_session = stream
    runtime.start()
    try:
        if not finished.wait(220):
            raise TimeoutError("USB measurement did not finish")
        if errors:
            raise RuntimeError(errors[0])
        Path(str(args.prefix) + "-host.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
    finally:
        runtime.stop()


if __name__ == "__main__":
    main()
