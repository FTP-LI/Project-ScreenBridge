"""Encode a BGRA frame-bridge stream using an available H.264 encoder."""
from fractions import Fraction
from functools import lru_cache
from itertools import chain
import ctypes as ct

import av


def copy_bgra_frame(width, height, stride, pixels):
    """Copy a capture buffer into a frame owned by FFmpeg, including padded rows."""
    row_bytes = width * 4
    if stride < row_bytes or len(pixels) != stride * height:
        raise ValueError("invalid BGRA buffer size")
    frame = av.VideoFrame(width, height, "bgra")
    plane = frame.planes[0]
    if stride == plane.line_size and len(pixels) == plane.buffer_size:
        plane.update(pixels)
    else:
        source = memoryview(pixels)
        target = memoryview(plane)
        for row in range(height):
            start = row * plane.line_size
            target[start:start + row_bytes] = source[row * stride:row * stride + row_bytes]
    return frame


@lru_cache(maxsize=1)
def _image_copy():
    try:
        copy = ct.WinDLL("mfplat").MFCopyImage
    except (OSError, AttributeError):
        return None
    copy.argtypes = [ct.c_void_p, ct.c_int32, ct.c_void_p, ct.c_int32,
                     ct.c_uint32, ct.c_uint32]
    copy.restype = ct.c_int32
    return copy


def copy_nv12_frame(width, height, stride, address):
    frame = av.VideoFrame(width, height, "nv12")
    copy = _image_copy()
    for plane in frame.planes:
        if copy:
            status = copy(plane.buffer_ptr, plane.line_size, address, stride, width, plane.height)
            if status < 0:
                raise OSError("failed to copy captured NV12 plane", status)
        else:
            for row in range(plane.height):
                ct.memmove(plane.buffer_ptr + row * plane.line_size, address + row * stride, width)
        address += stride * plane.height
    frame.colorspace = 1  # AVColorSpace.BT709
    frame.color_range = 1  # MPEG limited range
    return frame


def open_encoder(width, height, fps, bit_rate, source_format="bgra"):
    nvenc_options = {"preset": "p2", "tune": "ull", "zerolatency": "1", "delay": "0"}
    if width * height >= 2800 * 1840 and fps >= 60:
        # At native 60 Hz a periodic unconstrained IDR can occupy the USB
        # writer for several refreshes. Bound bursts while retaining VBR for
        # inexpensive desktop updates and the normal one-second recovery GOP.
        nvenc_options.update({
            "preset": "p1", "surfaces": "2", "rc-lookahead": "0", "rc": "vbr",
            "maxrate": str(bit_rate), "bufsize": str(bit_rate * 3 // fps),
        })
    candidates = (
        ("h264_nvenc", source_format, nvenc_options),
        ("h264_qsv", "nv12", {"async_depth": "1"}),
        ("h264_amf", "nv12", {"usage": "ultralowlatency"}),
        ("libx264", "yuv420p", {"preset": "ultrafast", "tune": "zerolatency"}),
    )
    errors = []
    for name, pixel_format, options in candidates:
        try:
            codec = av.CodecContext.create(name, "w")
            codec.width = width
            codec.height = height
            codec.pix_fmt = pixel_format
            if source_format == "nv12":
                codec.colorspace = 1
                codec.color_range = 1
            codec.bit_rate = bit_rate
            codec.framerate = Fraction(fps, 1)
            codec.time_base = Fraction(1, 1000000)
            codec.max_b_frames = 0
            codec.gop_size = fps
            codec.options = options
            codec.open()
            return codec
        except (av.FFmpegError, ValueError) as exc:
            errors.append(f"{name}: {exc}")
    raise RuntimeError("Could not open an H.264 encoder: " + ", ".join(errors))


def send_bgra_stream(sender, frames, *, width=1920, height=1080, fps=30, bit_rate=8000000, send_stop=True, start_sequence=0):
    """Send (timestamp_us, stride_bytes, pixels) frames in capture order."""
    frames = iter(frames)
    first = next(frames, None)
    source_format = (first[2].format.name if first is not None and isinstance(first[2], av.VideoFrame)
                     else "bgra")
    codec = open_encoder(width, height, fps, bit_rate, source_format)
    sender.send_capability(width, height, fps)
    sequence = start_sequence

    def send_packets(packets):
        nonlocal sequence
        for packet in packets:
            timestamp_us = int(packet.pts * packet.time_base * 1000000)
            sender.send_access_unit(sequence, timestamp_us, packet.is_keyframe, bytes(packet))
            sequence = (sequence + 1) & 0xFFFFFFFF

    previous_timestamp = -1
    for timestamp_us, stride, pixels in chain(() if first is None else (first,), frames):
        if timestamp_us <= previous_timestamp:
            raise ValueError("capture timestamps must increase")
        previous_timestamp = timestamp_us
        if isinstance(pixels, av.VideoFrame):
            frame = pixels
            if (frame.width, frame.height) != (width, height) or frame.format.name not in ("bgra", "nv12"):
                raise ValueError("unexpected encoder frame format")
        else:
            frame = copy_bgra_frame(width, height, stride, pixels)
        if codec.pix_fmt != frame.format.name:
            frame = frame.reformat(format=codec.pix_fmt)
        frame.pts = timestamp_us
        frame.time_base = codec.time_base
        send_packets(codec.encode(frame))
    send_packets(codec.encode(None))
    if send_stop:
        sender.send_stop(sequence)
    return sequence
