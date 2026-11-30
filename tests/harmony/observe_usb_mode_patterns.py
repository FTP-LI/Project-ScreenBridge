"""Check device-reported AVC dimensions and panel geometry at each USB test-pattern change."""
import argparse, json, re, subprocess, tempfile, time
from pathlib import Path
import av

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('hdc')
    ap.add_argument('target')
    ap.add_argument('state', type=Path)
    ap.add_argument('output', type=Path)
    ap.add_argument('--stages', type=int, default=5)
    args = ap.parse_args()
    remote = '/data/local/tmp/screenbridge-usb-mode-check.jpeg'

    def hdc(*cmd):
        result = subprocess.run([args.hdc, '-t', args.target, *cmd], capture_output=True, timeout=10, check=True)
        text = result.stdout.decode(errors='replace')
        if '[Fail' in text:
            raise RuntimeError(text)
        return text
    rows = []
    deadline = time.monotonic() + 92
    try:
        with tempfile.TemporaryDirectory() as folder:
            for expected in range(args.stages):
                while time.monotonic() < deadline:
                    if args.state.exists():
                        stage, w, h = json.loads(args.state.read_text())
                        if stage > expected:
                            raise RuntimeError('missed mode')
                        if stage == expected:
                            break
                    time.sleep(0.15)
                else:
                    raise TimeoutError('mode did not arrive')
                for attempt in range(8):
                    service = hdc('shell', 'hidumper -s AVCodecService')
                    codec = re.search('CallerProcessName\\s*-\\s*com\\.screenbridge\\.screenbridge\\b(?:(?!CallerProcessName)[\\s\\S])*?CodecName\\s*-\\s*(\\S+)\\s+Width\\s*-\\s*(\\d+)\\s+Height\\s*-\\s*(\\d+)', service)
                    if codec and int(codec.group(3)) == h and (w <= int(codec.group(2)) < w + 32):
                        break
                    time.sleep(0.3)
                else:
                    raise RuntimeError('decoder did not switch to the expected mode')
                image = Path(folder) / f'mode{stage}.jpeg'
                hdc('shell', 'snapshot_display', '-f', remote)
                hdc('file', 'recv', remote, str(image))
                with av.open(str(image)) as media:
                    frame = next(media.decode(video=0)).reformat(format='rgb24')
                plane = frame.planes[0]
                pixels = memoryview(plane)
                W, H = (frame.width, frame.height)

                def rgb(x, y):
                    offset = y * plane.line_size + 3 * x
                    return list(pixels[offset:offset + 3])
                samples = [rgb(0, H // 2), rgb(W - 1, H // 2), rgb(W // 2, 0), rgb(W // 2, H - 1)]
                expected_rgb = [[240, 0, 0], [0, 240, 0], [0, 0, 240], [240, 240, 0]]
                expected_rgb = [expected_rgb[(i + stage) % 4] for i in range(4)]
                expected_box = [(96 + 4 * stage) * W / w, (96 + 4 * stage) * H / h]
                box = [sum((min(rgb(x, H // 2)) > 190 for x in range(W))), sum((min(rgb(W // 2, y)) > 190 for y in range(H)))]
                box_match = all((abs(a - b) <= 3 for a, b in zip(box, expected_box)))
                match = all((max((abs(x - y) for x, y in zip(a, b))) < 60 for a, b in zip(samples, expected_rgb)))
                rows.append(dict(stage=stage, encoded=[w, h], codec=codec.group(1), decoder=[int(x) for x in codec.groups()[1:]], panel=[W, H], edge_rgb=samples, edges_match=match, center_box_pixels=box, source_square_side=96 + 4 * stage, expected_box_match=box_match))
                print(rows[-1], flush=True)
                if not match or not box_match:
                    raise RuntimeError('panel edge mismatch')
    finally:
        hdc('shell', 'rm', '-f', remote)
        args.output.write_text(json.dumps(rows, indent=2))
if __name__ == '__main__':
    main()
