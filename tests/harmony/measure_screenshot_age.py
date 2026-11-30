"""Bound the age of actual tablet screenshot content against the host drawing clock."""
import argparse
import json
import re
import statistics
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from sample_numbered_desktop import decode

clock = time.perf_counter_ns

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hdc")
    parser.add_argument("target")
    parser.add_argument("drawing_log", type=Path, help="written when numbered_desktop.py exits")
    parser.add_argument("output", type=Path)
    parser.add_argument("--count", type=int, default=18)
    args = parser.parse_args()
    def run(*cmd):
        r = subprocess.run([args.hdc, "-t", args.target, *cmd], capture_output=True, check=True, timeout=10)
        if b"[Fail" in r.stdout:
            raise RuntimeError("HDC command failed")
        return r.stdout.decode(errors="replace")
    def calibrate():
        intervals = []
        for _ in range(8):
            before = clock()
            date = int(run("shell", "date +%s%N").strip())
            after = clock()
            intervals.append((before-date, after-date))
        return max(low for low, _ in intervals), min(high for _, high in intervals)

    remote = "/data/local/tmp/screenbridge-age-" + uuid.uuid4().hex + ".jpeg"
    samples = []
    first = calibrate()
    try:
        with tempfile.TemporaryDirectory() as temp:
            for i in range(args.count):
                before = clock()
                output = run("shell", f"date +%s%N; snapshot_display -f {remote} -w 700 -h 460 >/dev/null && date +%s%N")
                after = clock()
                dates = re.findall(r"(?m)^\s*(\d{19})\s*$", output)
                if len(dates) != 2:
                    raise RuntimeError("invalid snapshot timestamps")
                file = Path(temp) / f"{i}.jpeg"
                run("file","recv",remote,str(file))
                samples.append((decode(file.read_bytes(), fill=True),before,after,*map(int,dates)))
    finally:
        run("shell","rm","-f",remote)
    last = calibrate()
    if any(a>b for a,b in (first,last)) or max(first[0],last[0])>min(first[1],last[1]):
        raise RuntimeError("inconsistent device clock calibration")
    # Use the envelope of both calibration intervals to allow drift during the run.
    lo = min(first[0],last[0])
    hi = max(first[1],last[1])
    deadline = time.monotonic()+60
    while not args.drawing_log.exists():
        if time.monotonic()>deadline:
            raise TimeoutError("missing source drawing log")
        time.sleep(.25)
    draws = dict(json.loads(args.drawing_log.read_text()))
    rows = []
    for number,before,after,a,b in samples:
        if number is None or number not in draws:
            continue
        lower = max(before,a+lo,draws[number])
        upper = min(after,b+hi)
        if upper < lower or b < a:
            raise RuntimeError("inconsistent source and capture clocks")
        rows.append(dict(source_id=number, age_lower_ms=(lower-draws[number])/1e6,
                         age_upper_ms=(upper-draws[number])/1e6, device_capture_ms=(b-a)/1e6))
    if not rows:
        raise RuntimeError("no screenshot matched the source")
    report = dict(requested=args.count, matched=len(rows), offset_interval_width_ms=(hi-lo)/1e6,
                  upper_ms_median=statistics.median(r["age_upper_ms"] for r in rows),
                  upper_ms_max=max(r["age_upper_ms"] for r in rows), samples=rows)
    args.output.write_text(json.dumps(report,indent=2),encoding="utf8")
    print({k:v for k,v in report.items() if k!="samples"})

if __name__ == "__main__":
    main()
