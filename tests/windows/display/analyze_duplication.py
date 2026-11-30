"""Align desktop duplication update timestamps with a display cadence measurement."""
import argparse
import json
import statistics
from pathlib import Path


def analyze(samples, cadence):
    start, stop = cadence["host_window_qpc_ns"]
    with samples.open() as stream:
        freq = int(next(stream))
        rows = [row for row in (list(map(int, line.split())) for line in stream)
                if start * freq < row[0] * 10**9 <= stop * freq]
    if len(rows) < 3 or any(row[1] < 1 for row in rows):
        raise ValueError("Missing desktop updates in measurement window")
    gaps = [(b[0] - a[0]) * 1000 / freq for a, b in zip(rows, rows[1:])]
    if min(gaps) <= 0:
        raise ValueError("Desktop update timestamps did not increase")
    result = dict(distinct_acquisitions=len(rows), reported_updates=sum(row[1] for row in rows),
                acquisitions_per_second=len(rows) * 10**9 / (stop - start),
                coalesced_acquisitions=sum(row[1] > 1 for row in rows),
                acquisition_timestamp_p95_ms=statistics.quantiles(gaps, n=100)[94],
                acquisition_timestamp_max_ms=max(gaps))
    if len(rows[0]) == 3:
        positions = [row[2] for row in rows]
        width = cadence["mode"][0]
        changes = sum(a >= 0 and b >= 0 and a != b for a, b in zip(positions, positions[1:]))
        result.update(marker_missing=positions.count(-1), marker_transitions=changes,
                      marker_changes_per_second=changes * freq / (rows[-1][0] - rows[0][0]),
                      consecutive_source_steps=sum(a >= 0 and b == (a+11) % (width-96)
                                                   for a, b in zip(positions, positions[1:])))
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("samples", "cadence", "output"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    result = analyze(args.samples, json.loads(args.cadence.read_text()))
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(result)
