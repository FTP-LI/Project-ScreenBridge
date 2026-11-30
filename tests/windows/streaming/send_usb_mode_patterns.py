"""Inject known resolution changes into one paired USB session for tablet validation."""
import argparse
import json
import sys
import threading
import time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'apps/windows/helper'), str(ROOT / 'apps/windows/streaming')]
from main import acquire_listener_slot, create_runtime
from h264_encoder import send_bgra_stream
from video_sender import VideoSender
MODES = [(1920, 1080), (1400, 920), (2100, 1380), (2800, 1840), (1920, 1080)]

def raster(width, height, stage):

    def px(b, g, r):
        return bytes((b, g, r, 255))
    body = px(40, 60, 85) if stage % 2 else px(80, 100, 35)
    red, green, blue, yellow = (px(0, 0, 240), px(0, 240, 0), px(240, 0, 0), px(0, 240, 240))
    sides = [red, green, blue, yellow]
    red, green, blue, yellow = [sides[(i + stage) % 4] for i in range(4)]
    row = red * 24 + body * (width - 48) + green * 24
    side = 96 + 4 * stage
    left = (width - side) // 2
    square_row = red * 24 + body * (left - 24) + px(240, 240, 240) * side + body * (width - left - side - 24) + green * 24
    above = (height - side) // 2 - 24
    return blue * (width * 24) + row * above + square_row * side + row * (height - 48 - side - above) + yellow * (width * 24)

def main():
    pa = argparse.ArgumentParser()
    pa.add_argument('components', type=Path)
    pa.add_argument('state', type=Path)
    args = pa.parse_args()
    if not acquire_listener_slot():
        raise RuntimeError('USB listener busy')
    rt = create_runtime(components_dir=args.components)
    done = threading.Event()
    errors = []

    def stream(transport, stopped, keyframe_sent):

        class Sender(VideoSender):

            def send_access_unit(self, idx, pts, key, payload):
                super().send_access_unit(idx, pts, key, payload)
                if key:
                    keyframe_sent()
        sender = Sender(transport)
        seq = 0
        start = time.perf_counter_ns()
        try:
            for stage, (width, height) in enumerate(MODES):
                pixels = raster(width, height, stage)

                def frames():
                    for i in range(100):
                        if stopped.wait(0.08):
                            return
                        if i == 5:
                            tmp = args.state.with_suffix('.tmp')
                            tmp.write_text(json.dumps([stage, width, height]), encoding='utf8')
                            tmp.replace(args.state)
                        yield ((time.perf_counter_ns() - start) // 1000, width * 4, pixels)
                seq = send_bgra_stream(sender, frames(), width=width, height=height, fps=60, bit_rate=max(8000000, width * height * 5), start_sequence=seq, send_stop=False)
                if stopped.is_set():
                    raise RuntimeError('early stop')
            sender.send_stop(seq)
        except Exception as exc:
            errors.append(str(exc))
            raise
        finally:
            done.set()
    rt._stream_session = stream
    rt.start()
    try:
        if not done.wait(100):
            raise TimeoutError('tablet did not complete all modes')
        if errors:
            raise RuntimeError(errors[0])
    finally:
        rt.stop()
if __name__ == '__main__':
    main()
