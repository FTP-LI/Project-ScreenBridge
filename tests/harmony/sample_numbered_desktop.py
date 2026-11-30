"""Read test pattern IDs from full tablet screenshots. Capture only aggregate evidence."""
import argparse
import io
import json
import subprocess
import tempfile
import time
from pathlib import Path
import av

def decode(image, *, fill=False):
    with av.open(io.BytesIO(image)) as container:
        frame = next(container.decode(video=0)).reformat(format="gray")
    width, height = frame.width, frame.height
    pixels = memoryview(frame.planes[0])
    stride = frame.planes[0].line_size
    scale = min(width/1920, height/1080)
    left, top = (width-1920*scale)/2, (height-1080*scale)/2
    def sample(x,y):
        if fill:
            return pixels[int(y * height / 1080) * stride + int(x * width / 1920)]
        return pixels[int(top+y*scale)*stride + int(left+x*scale)]
    values = [sample(205+c*100,y) for y in (495,665) for c in range(16)]
    if any(64<v<192 for v in values):
        return None
    bits = [int(v>=192) for v in values]
    if bits[:2]!=[1,0] or bits[14:16]!=[0,1] or bits[16:]!=[1-b for b in bits[:16]]:
        return None
    return sum(bits[i+2]<<i for i in range(12))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hdc")
    parser.add_argument("target")
    parser.add_argument("output",type=Path)
    parser.add_argument("--count",type=int,default=30)
    parser.add_argument("--fill", action="store_true", help="sample a desktop stretched to the panel edges")
    parser.add_argument("--size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"))
    args=parser.parse_args()
    samples=[]
    remote="/data/local/tmp/screenbridge-numbered-sample.jpeg"
    hdc=[args.hdc,"-t",args.target]
    def run(*command):
        result=subprocess.run(hdc+list(command),capture_output=True,timeout=10,check=True)
        if b"[Fail" in result.stdout:
            raise RuntimeError("HDC capture failed")
    try:
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"frame.jpeg"
            for _ in range(args.count):
                before=time.perf_counter_ns()
                size = ["-w", str(args.size[0]), "-h", str(args.size[1])] if args.size else []
                run("shell","snapshot_display","-f",remote,*size)
                after=time.perf_counter_ns()
                path.unlink(missing_ok=True)
                run("file","recv",remote,str(path))
                samples.append([before,after,decode(path.read_bytes(), fill=args.fill)])
    finally:
        run("shell","rm","-f",remote)
    args.output.write_text(json.dumps(samples),encoding="utf8")

if __name__=="__main__":
    main()
