"""Summarize consecutive IDD frame-processing intervals in the measured host window."""
import argparse
import json
import statistics
import subprocess
from pathlib import Path


def summarize(lines, window):
    freq = int(next(lines))
    if freq <= 0:
        raise ValueError("missing ETL performance counter frequency")
    intervals = []
    previous = None
    excluded = 0
    workers = set()
    for line in lines:
        pid, tid, frame, display, acquired, submitted, mapped, ended = map(int, line.split())
        if not (window[0] * freq <= ended * 10**9 <= window[1] * freq):
            continue
        workers.add((pid, tid))
        if not acquired <= submitted <= mapped <= ended:
            raise ValueError("invalid driver timestamps")
        if previous:
            old_frame, old_end = previous
            if (frame - old_frame) % 2**32 == 1 and old_end <= acquired:
                marks = [old_end, acquired, submitted, mapped, ended]
                intervals.append([(b - a) * 1000 / freq for a, b in zip(marks, marks[1:])])
            else:
                excluded += 1
        previous = frame, ended
    if len(workers) != 1 or not intervals:
        raise ValueError("expected consecutive frame records from one driver thread")
    names = ("until_next_acquire", "queue_copy_and_finish", "map_readback", "publish_and_unmap")

    def stats(rows):
        result = {"count": len(rows)}
        if rows:
            for name, samples in zip((*names, "total"), zip(*(r + [sum(r)] for r in rows))):
                result[name] = {"median_ms": statistics.median(samples), "max_ms": max(samples)}
        return result

    return {"excluded_nonconsecutive_intervals": excluded, "all": stats(intervals),
            "over_25_ms": stats([r for r in intervals if sum(r) > 25])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reader", "etl", "surface", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    decoded = subprocess.run([args.reader.resolve(), args.etl], capture_output=True, text=True)
    if decoded.returncode:
        raise SystemExit(decoded.stderr or "ETL reader failed")
    window = json.loads(args.surface.read_text())["host_window_qpc_ns"]
    result = summarize(iter(decoded.stdout.splitlines()), window)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
