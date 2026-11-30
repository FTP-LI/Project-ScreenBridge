"""Run the reference GPU encoder and verify a 1080p30 stream without USB hardware."""
import argparse
import io
import random
import sys
from pathlib import Path

import av

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps/windows/streaming"))
from h264_encoder import send_bgra_stream
from video_sender import VideoSender
from protocol import FrameReader
from video_packet import AccessAssembler


class MemoryTransport(io.BytesIO):
    max_packet = 512

    def write(self, data, timeout_ms):
        return super().write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='save the verified Annex B stream')
    args = parser.parse_args()
    width, height, fps = 1920, 1080, 30
    # Alternate luminance and include row padding to exercise capture pitch.
    stride = width * 4 + 64
    shades = [(bytes([level, level, level, 255]) * width + bytes(64)) * height
              for level in (32, 200)]
    # A textured first keyframe exercises SBV1 reassembly across SBP1 frames.
    first_frame = bytearray(shades[0])
    first_frame[stride * 64:] = random.Random(17).randbytes(stride * (height - 64))
    frames = ((i * 1000000 // fps, stride, first_frame if i == 0 else shades[i % 2]) for i in range(60))
    stream = MemoryTransport()
    send_bgra_stream(VideoSender(stream), frames, width=width, height=height, fps=fps)
    length = stream.tell()
    stream.seek(0)
    reader = FrameReader(lambda size, timeout: stream.read(size))
    assembler = AccessAssembler(2 * 1024 * 1024)
    decoder = av.CodecContext.create("h264", "r")
    pictures = []
    elementary_stream = bytearray()
    keyframes = []
    timestamps = []
    sequence = 0
    while True:
        index, payload = reader.read_frame(5000)
        assert sequence == index
        sequence += 1
        message = assembler.push(payload)
        if message is None:
            continue
        if message.kind == "stop":
            assert message.access_unit == 60
            break
        if message.kind == "capability":
            assert sequence == 1
            continue
        assert message.access_unit == len(timestamps)
        timestamps.append(message.timestamp_us)
        if message.keyframe:
            keyframes.append(message.access_unit)
        elementary_stream.extend(message.payload)
        pictures.extend(decoder.decode(av.Packet(message.payload)))
    pictures.extend(decoder.decode(None))
    assert not reader.buffer and stream.tell() == length
    assert timestamps == [i * 1000000 // fps for i in range(60)]
    assert len(pictures) == 60 and keyframes[0] == 0
    for i, picture in enumerate(pictures):
        assert (picture.width, picture.height) == (width, height)
        luma = memoryview(picture.planes[0])[0]
        assert (luma > 128) == bool(i % 2), (i, luma)
    assert sequence > len(pictures) + 2, "no fragmented access unit observed"
    if args.output:
        args.output.write_bytes(elementary_stream)
    print(f"decoded={len(pictures)} size={width}x{height} configured_fps={fps} "
          f"keyframes={keyframes} sbp1_frames={sequence} wire_bytes={length}")


if __name__ == "__main__":
    main()
