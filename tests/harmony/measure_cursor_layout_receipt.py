"""Bound host cursor step to tablet overlay layout with a timestamp on returned device logs."""
import argparse
import ctypes as ct
from ctypes import wintypes
import json
import queue
import random
import re
import statistics
import subprocess
import threading
import time
from pathlib import Path

def measure(hdc, target, output):
    u = ct.windll.user32
    u.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    saved = wintypes.POINT()
    if not u.GetCursorPos(ct.byref(saved)):
        raise ct.WinError()
    proc = subprocess.Popen([hdc, "-t", target, "shell", "hilog -t app -v monotonic"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    events = queue.Queue()
    def consume():
        for line in iter(proc.stdout.readline, b""):
            receipt = time.perf_counter_ns()
            match = re.search(rb"\[SBLayoutProbe\] (\d+),(\d+)", line)
            if match:
                events.put((int(match[1]), int(match[2]), receipt))
    thread = threading.Thread(target=consume, daemon=True)
    thread.start()
    results = []
    rng = random.Random(time.time_ns())
    try:
        time.sleep(1)
        for x in rng.sample(range(300,1700), 31):
            y = rng.randint(570, 670)
            start = time.perf_counter_ns()
            if not u.SetCursorPos(x-2100,y):
                raise ct.WinError()
            deadline = time.monotonic()+2
            while time.monotonic()<deadline:
                try:
                    a,b,t = events.get(timeout=max(.001,deadline-time.monotonic()))
                except queue.Empty:
                    break
                if t>=start and abs(a-x)<=1 and abs(b-y)<=1:
                    results.append((t-start)/1e6)
                    break
            if not results and time.monotonic() >= deadline:
                raise RuntimeError("no matching tablet layout receipt")
            time.sleep(rng.uniform(.06,.14))
    finally:
        u.SetCursorPos(saved.x,saved.y)
        proc.terminate()
        proc.wait(timeout=5)
    if len(results)<28:
        raise RuntimeError(f"matched only {len(results)} of 31 events")
    report=dict(mode=[2100,1380],requested=31,matched=len(results),upper_ms=results,
                median_upper_ms=statistics.median(results),p95_upper_ms=statistics.quantiles(results,n=100,method="inclusive")[94],
                maximum_upper_ms=max(results))
    output.write_text(json.dumps(report,indent=2))
    print({k:v for k,v in report.items() if k!="upper_ms"})
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("hdc");p.add_argument("target");p.add_argument("output",type=Path)
    a=p.parse_args();measure(a.hdc,a.target,a.output)

