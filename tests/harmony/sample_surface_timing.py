"""Sample the Harmony RenderService records for the ScreenBridge desktop surface."""
import argparse
import json
import re
import statistics
import subprocess
import time
from pathlib import Path


def read_records(hdc, target):
    result = subprocess.run(
        [hdc, "-t", target, "shell", 'hidumper -s RenderService -a "desktopSurface fps"'],
        capture_output=True, timeout=10, check=True,
    )
    text = result.stdout.decode(errors="replace")
    header = "surface [desktopSurface]:"
    if header not in text:
        raise RuntimeError("desktopSurface is unavailable")
    records = set()
    for line in text.split(header, 1)[1].splitlines():
        match = re.fullmatch(r"\s*(\d{10,}):(\d{10,})\s*", line)
        if match:
            records.add(tuple(map(int, match.groups())))
        elif line.strip() and records:
            break
    if not records:
        raise RuntimeError("desktopSurface has no timestamp records")
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hdc", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows = read_records(args.hdc, args.target)
    start = max(b for a, b in rows)
    end = start + 30_000_000_000
    deadline = time.monotonic() + 40
    while max(b for a, b in rows) < end:
        if time.monotonic() >= deadline:
            raise RuntimeError("insufficient changing content for a 30-second sample")
        time.sleep(0.65)
        block = read_records(args.hdc, args.target)
        if rows.isdisjoint(block):
            raise RuntimeError("sample windows do not overlap")
        rows.update(block)
    pairs = sorted((a - start, b - start) for a, b in rows if start < b <= end)
    ticks = sorted({b for a, b in pairs})
    gaps = [(b - a) / 1e6 for a, b in zip(ticks, ticks[1:])]
    if len(gaps) < 2:
        raise RuntimeError("too few distinct surface records")
    report = dict(surface="desktopSurface", duration_seconds=30, distinct_records=len(pairs),
                  distinct_second_timestamps=len(ticks), timestamps_per_second=len(ticks) / 30,
                  interval_ms_median=statistics.median(gaps),
                  interval_ms_p95=statistics.quantiles(gaps, n=100)[94],
                  maximum_interval_ms=max(gaps), relative_timestamp_pairs_ns=pairs)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"{len(ticks)} distinct timestamps in 30 seconds")


if __name__ == "__main__":
    main()
