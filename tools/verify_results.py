"""Recalculate WebGIS results from the exported indicators using Python 3 only.

Run python tools/verify_results.py [path/to/data.js]. No JavaScript is executed.
The checks begin with the exported cells, not the original ArcMap layers.
"""
import argparse
import json
import math
from pathlib import Path
import random


def check(condition, message):
    if not condition:
        raise ValueError(message)


def weight_draws():
    """Match the original NumPy RandomState seed and Dirichlet(1, 1, 1) draws."""
    # Both engines use MT19937. Initialize the 624 words as in legacy RandomState.
    state = [20261204]
    for i in range(1, 624):
        x = state[-1]
        state.append((1812433253 * (x ^ (x >> 30)) + i) & 0xffffffff)
    rng = random.Random(0)
    rng.setstate((3, tuple(state) + (624,), None))
    for _ in range(1000):
        while True:
            # Normalizing three independent exponentials gives a uniform simplex draw.
            raw = [-math.log1p(-rng.random()) for _ in range(3)]
            weights = tuple(v / sum(raw) for v in raw)
            if min(weights) >= 0.15 and max(weights) <= 0.60:
                yield weights
                break


def verify_grid(scale, grid, count):
    cells = sorted(grid["cells"], key=lambda c: c["id"])
    check(len(cells) == len({c["id"] for c in cells}) == count, "Cell count or duplicate ID")
    fields = ("damage", "population", "distance")
    ranges = []
    for field in fields:
        valid = [c[field] for c in cells if c[field] is not None]
        check(all(math.isfinite(v) and v >= 0 for v in valid), field)
        ranges.append((min(valid), max(valid)))

    rated, values = [], []
    for c in cells:
        key = c["id"]
        check(key.startswith("G" + scale + "_") and 0 < c["area"] <= int(scale)**2, key)
        counts = [c[f] for f in ("destroyed", "severe", "moderate")]
        check(all(type(n) is int and n >= 0 for n in counts) and sum(counts) == c["damage"], key)
        ready = all(c[f] is not None for f in fields)
        check(c["eligible"] == (ready and c["damage"] > 0), key + " eligibility")
        check(c["eligible"] == (c["threshold"] is not None), key + " threshold")
        if not ready:
            check(all(c[k] is None for k in ("rank", "score", "stability"))
                  and c["parts"] == [None] * 3, key + " incomplete indicators")
            continue
        v = tuple((c[f] - lo) / (hi - lo) for f, (lo, hi) in zip(fields, ranges))
        check(len(c["parts"]) == 3 and all(abs(x/3 - y) < 1e-12
              for x, y in zip(v, c["parts"])), key + " contributions")
        check(abs(math.fsum(v)/3 - c["score"]) < 1e-12, key + " score")
        rated.append(c)
        values.append(v)

    cutoff = math.ceil(len(rated) / 5)
    check(len(rated) == grid["scored"] and cutoff == grid["topCutoff"], "Scored cell counts")
    check(sum(c["damage"] for c in cells) == grid["damageRecords"], "Damage total")
    check(sum(c["damage"] > 0 for c in cells) == grid["damagedCells"], "Damaged cell count")
    ranked = sorted(rated, key=lambda c: -c["score"])
    for rank, c in enumerate(ranked, 1):
        check(rank == c["rank"], c["id"] + " rank")

    # Stable sorting preserves ascending cell ID for ties at the top-20% cutoff.
    hits = [0] * len(rated)
    for a, b, d in weight_draws():
        scores = [a*x + b*y + d*z for x, y, z in values]
        for i in sorted(range(len(rated)), key=scores.__getitem__, reverse=True)[:cutoff]:
            hits[i] += 1
    for c, n in zip(rated, hits):
        check(c["stability"] == n/10, c["id"] + " stability")
    eligible = [c for c in ranked if c["damage"] > 0]
    check(grid["damagedCells"] - len(eligible) == grid["damageWithoutScore"], "Eligibility count")
    return eligible


def verify_coverage(cells, summaries):
    check(set(summaries) == {"10", "20", "30", "100"}, "Missing saved scenarios")
    total = math.fsum(c["area"] for c in cells)
    cumulative = [0.0]
    for c in cells:
        cumulative.append(cumulative[-1] + c["area"])
        # The export rounds each cell area to four decimal places in square metres.
        check(abs(100 * cumulative[-1] / total - c["threshold"]) < 1e-7, c["id"] + " coverage")
    for cap in range(101):
        n = sum(area <= total * cap / 100 + 1e-6 for area in cumulative[1:])
        selected = [c for c in cells if c["threshold"] <= cap]
        check(selected == cells[:n], f"Selection at {cap}%")
        if str(cap) in summaries:
            row = summaries[str(cap)]
            expected = dict(TargetPct=cap, EligibleCells=len(cells), Eligible_ha=total/10000,
                            SelectedCells=n, Selected_ha=cumulative[n]/10000,
                            ActualPct=100*cumulative[n]/total,
                            DamageRecords=sum(c["damage"] for c in selected))
            for k, value in expected.items():
                check(abs(row[k] - value) < 1e-6, f"Summary at {cap}% / {k}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", nargs="?", type=Path,
                        default=Path(__file__).resolve().parent.parent / "docs" / "data.js")
    source = parser.parse_args().data.read_text(encoding="utf-8-sig").strip()
    name, _, payload = source.partition("=")
    check(name.strip() == "window.JOBAR_DATA", "Expected the WebGIS data.js export")
    data = json.loads(payload.strip().rstrip(";"))
    for scale, count in (("100", 3655), ("250", 572)):
        grid, summaries = data["grids"][scale], data["coverage"][scale]
        eligible = verify_grid(scale, grid, count)
        verify_coverage(eligible, summaries)
        row = summaries["30"]
        print(f"{scale} m | {count:,} cells | {grid['scored']:,} scored | {len(eligible):,} eligible"
              f" | 30% cap: {row['SelectedCells']} cells, {row['Selected_ha']:.2f} ha")
        if scale == "100":
            sample = next(c for c in eligible if c["id"] == "G100_R062_C014")
            print(f"Jobar {sample['id']} | score {100*sample['score']:.1f}/100 | rank {sample['rank']}"
                  f" | stability {sample['stability']:.1f}% | first whole cap {math.ceil(sample['threshold'])}%")
    print("PASS | Both grids, 1,000 weight draws per grid, all 101 caps and eight saved scenarios.")


if __name__ == "__main__":
    main()
