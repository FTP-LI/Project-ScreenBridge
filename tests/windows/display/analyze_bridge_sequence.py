"""Bound shared-memory write time using adjacent observations of sequence transitions."""
import argparse
import itertools
import json
import statistics
from pathlib import Path


def summarize(values):
    return dict(median=statistics.median(values), p95=statistics.quantiles(values, n=100)[94], maximum=max(values))


def analyze(samples, surface):
    with samples.open() as stream:
        freq = int(next(stream))
        start, stop = json.loads(surface.read_text())["host_window_qpc_ns"]
        rows = [(t, s) for t, s in (map(int, line.split()) for line in stream)
                if start * freq <= t * 10**9 <= stop * freq]
    phases = []
    for seq, group in itertools.groupby(rows, lambda item: item[1]):
        ticks = [t for t, _ in group]
        phases.append((seq, ticks[0], ticks[-1]))
    scale = 1000 / freq
    writes, other, slow_write, slow_other = [], [], [], []
    for previous, odd, even, following in zip(phases, phases[1:], phases[2:], phases[3:]):
        if odd[0] % 2 != 1 or [previous[0]+i for i in range(1,4)] != [odd[0], even[0], following[0]]:
            continue
        # The write begins after the last previous-even observation and ends by the first even observation.
        upper = (even[1]-previous[2])*scale
        outside_lower = (previous[2]-previous[1])*scale
        writes.append(upper)
        other.append(outside_lower)
        # Lower bound between completions (first observed previous even may lag the actual completion).
        if (odd[2]-previous[1])*scale > 25:
            slow_write.append(upper)
            slow_other.append(outside_lower)
    return dict(observed_s=(rows[-1][0]-rows[0][0])/freq, sample_count=len(rows),
                poll_interval_ms=summarize([(b[0]-a[0])*scale for a,b in zip(rows,rows[1:])]),
                complete_sequences=len(writes), write_upper_ms=summarize(writes),
                preceding_outside_write_lower_ms=summarize(other), intervals_proven_over_25ms=len(slow_write),
                long_interval_write_upper_ms=summarize(slow_write) if len(slow_write)>1 else slow_write,
                long_interval_preceding_outside_write_lower_ms=summarize(slow_other) if len(slow_other)>1 else slow_other)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("samples", "surface", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    report = analyze(args.samples, args.surface)
    args.output.write_text(json.dumps(report, indent=2))
    print(report)
