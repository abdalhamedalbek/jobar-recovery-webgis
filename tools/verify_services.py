"""Check service markers and route references against both published grids."""
from collections import Counter
import json
from pathlib import Path

from verify_results import check


def read_export(filename, variable):
    source = (Path(__file__).resolve().parents[1] / "docs" / filename).read_text(encoding="utf-8-sig")
    name, _, payload = source.partition("=")
    check(name.strip() == "window." + variable, "Unexpected export in " + filename)
    return json.loads(payload.strip().rstrip(";"))


def main():
    data = read_export("data.js", "JOBAR_DATA")
    services = read_export("services-data.js", "JOBAR_SERVICES")
    points, nearest = services["points"], services["nearest"]
    counts = Counter(p["kind"] for p in points)
    check(len(points) == 251 and len(counts) == 38, "Unexpected service record or type count")
    for kind, expected in (("hospital", 8), ("clinic", 3), ("pharmacy", 8)):
        check(counts[kind] == expected, "Unexpected count for " + kind)
    sites = {p["key"] for p in points if p["kind"] in ("hospital", "clinic")}
    check(len(sites) == 11, "Duplicate facility keys")
    left, top, right, bottom = data["extent"]
    for p in points:
        check(left <= p["x"] <= right and top <= p["y"] <= bottom, "Out of bounds " + p["key"])
    routed = set()
    for scale, expected in (("100", 3001), ("250", 475)):
        cells = data["grids"][scale]["cells"]
        ids = {c["id"] for c in cells if c["distance"] is not None}
        check(len(ids) == expected, "Unexpected routed cell count on " + scale + " m grid")
        for cell in cells:
            if cell["distance"] is None:
                check(cell["score"] is None, "Score without distance for " + cell["id"])
            else:
                check(nearest.get(cell["id"]) in sites, "Unknown destination for " + cell["id"])
        routed.update(ids)
        print(f"{scale} m | {len(ids):,} routes | {len(cells) - len(ids):,} unavailable")
    check(routed == set(nearest), "Extra destination references")
    print(f"PASS | {len(points)} records, {len(counts)} types and {len(sites)} health destinations")


if __name__ == "__main__":
    main()
