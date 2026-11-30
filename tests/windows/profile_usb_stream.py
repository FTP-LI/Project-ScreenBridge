"""Profile a paired ScreenBridge USB session with the packaged Python."""
import argparse
import functools
import json
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root/"apps/windows/helper"), str(root/"apps/windows/streaming")]
import video_session
from main import acquire_listener_slot, create_runtime
from video_sender import VideoSender

clock = time.perf_counter_ns
encode_session = video_session._encode_session

def read_pattern_id(frame):
    if (frame.width, frame.height) != (1920, 1080):
        return None
    plane = frame.planes[0]
    pixels = memoryview(plane)
    cells = [pixels[y * plane.line_size + 4 * (205 + 100 * col)]
             for y in (495, 665) for col in range(16)]
    if any(64 < value < 192 for value in cells):
        return None
    bits = [int(value >= 192) for value in cells]
    if bits[:2] != [1, 0] or bits[14:16] != [0, 1] or bits[16:] != [1 - b for b in bits[:16]]:
        return None
    return sum(bit << i for i, bit in enumerate(bits[2:14]))


def profile_encoder(reader, channel, cancelled, *, folder, numbered):
    import display_stream

    original = display_stream.bridge_frames
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as log:
        def timed_frames(*args, **kwargs):
            frames = original(*args, **kwargs)
            try:
                while True:
                    before = clock()
                    frame = next(frames, None)
                    after = clock()
                    if frame is None:
                        return
                    pts, _, image = frame[1]
                    number = read_pattern_id(image) if numbered else None
                    log.write(json.dumps([pts, before, after, number]) + "\n")
                    yield frame
            finally:
                frames.close()

        display_stream.bridge_frames = timed_frames
        encode_session(reader, channel, cancelled)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("components", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("arm", type=Path)
    parser.add_argument("--numbered", action="store_true")
    args = parser.parse_args()
    if not acquire_listener_slot():
        raise RuntimeError("existing helper is active")

    sends = []
    original = VideoSender.send_access_unit
    def timed_unit(self, index, pts, key, payload):
        begin = clock()
        original(self, index, pts, key, payload)
        sends.append((clock(), begin, pts, len(payload)))

    VideoSender.send_access_unit = timed_unit
    with tempfile.TemporaryDirectory() as folder:
        video_session._encode_session = functools.partial(profile_encoder, folder=folder, numbered=args.numbered)
        runtime = create_runtime(components_dir=args.components)
        runtime.start()
        try:
            deadline = time.monotonic() + 90
            while not args.arm.exists():
                if time.monotonic() > deadline:
                    raise TimeoutError("sample not armed")
                time.sleep(.1)
            start = clock()
            time.sleep(32)
        finally:
            runtime.stop()

        if not runtime._video_lock.acquire(timeout=8):
            raise TimeoutError("encoder did not finish writing its measurements")
        runtime._video_lock.release()
        logs = list(Path(folder).iterdir())
        if len(logs) != 1:
            raise RuntimeError("sample requires one continuous encoder session")
        reads = {}
        for line in logs[0].read_text().splitlines():
            pts, before, after, number = json.loads(line)
            reads[pts] = before, after, number
        selected = []
        for end, begin, pts, size in sends:
            if start < end <= start + 30_000_000_000:
                before, after, number = reads[pts]
                durations = (end-start, after-before, begin-after, end-begin)
                row = [round(value/1e6, 3) for value in durations] + [size]
                selected.append(row + [number] if args.numbered else row)
        if not selected:
            raise RuntimeError("no successfully transmitted access units in sampling window")
        columns = ["send_end_ms", "acquire_wait_copy_ms", "prepare_encode_ipc_ms", "packetize_usb_ms", "encoded_bytes"]
        if args.numbered:
            columns.append("source_id")
        args.output.write_text(json.dumps(dict(duration_s=30, columns=columns, frames=selected)), encoding="utf8")


if __name__ == "__main__":
    main()
