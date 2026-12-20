from __future__ import print_function

import json
import math
import os
import sys

import arcpy

from analyze_grid_250m import NORM_TABLE, OUTPUT, RUNS_TABLE, make_table
from build_damage_indicator import GDB, MAP
from build_grid_250m import AREA_TOL, CENTERS, GRID, SIZE, origin, study_mask
from build_normalized_indicators import add_to_map, local_layers, path_key
from build_priority_sensitivity import OUTPUT as OUTPUT_100M, RUN_COUNT, TOP_SHARE


COMPARISON = "Grid_100m_250m_Comparison"
RANK_FIELDS = ["Priority_Rank", "DamageFocus_Rank", "HealthFocus_Rank", "MC_Top20_Count"]
SCENARIOS = ["Equal weights", "Damage focus", "Health access focus", "Top in all 1000 runs"]
COMPARISON_FIELDS = (
    ("Scenario", "TEXT", 40),
    ("Scored100m", "LONG", None),
    ("Scored250m", "LONG", None),
    ("CommonScored_ha", "DOUBLE", None),
    ("High100m_ha", "DOUBLE", None),
    ("High250m_ha", "DOUBLE", None),
    ("HighBoth_ha", "DOUBLE", None),
    ("Jaccard_Pct", "DOUBLE", None),
)
PUBLISHED = (GRID, CENTERS, OUTPUT, NORM_TABLE, RUNS_TABLE, COMPARISON)


def eligible_cells(path, mask):
    rows = []
    with arcpy.da.SearchCursor(path, ["CellID", "SHAPE@"] + RANK_FIELDS) as cursor:
        for cell_id, shape, base, damage, health, runs in cursor:
            if base is not None:
                rows.append((cell_id, shape, (base, damage, health, runs)))
    top_count = int(math.ceil(TOP_SHARE * len(rows)))
    cells = [(
        cell_id, shape, shape.intersect(mask, 4),
        tuple(rank <= top_count for rank in ranks[:3]) + (ranks[3] == RUN_COUNT,),
    ) for cell_id, shape, ranks in rows]
    return cells


def extent_indices(extent, x0, y0):
    return (int(math.floor((extent.XMin - x0 + 0.001) / SIZE)),
            int(math.floor((extent.YMin - y0 + 0.001) / SIZE)),
            int(math.ceil((extent.XMax - x0 - 0.001) / SIZE)),
            int(math.ceil((extent.YMax - y0 - 0.001) / SIZE)))


def compare(stage):
    mask = study_mask()
    x0, y0 = origin()
    fine = eligible_cells(os.path.join(GDB, OUTPUT_100M), mask)
    coarse = eligible_cells(os.path.join(stage, OUTPUT), mask)
    coarse_index = {}
    for _, square, clipped, high in coarse:
        x, y, _, _ = extent_indices(square.extent, x0, y0)
        if (x, y) in coarse_index:
            raise RuntimeError("Unexpected overlap of 250 m squares")
        coarse_index[x, y] = (clipped, high)

    common = 0.0
    area_fine = [0.0] * len(SCENARIOS)
    area_coarse = [0.0] * len(SCENARIOS)
    area_both = [0.0] * len(SCENARIOS)
    for _, _, fine_zone, fine_high in fine:
        xmin, ymin, xmax, ymax = extent_indices(fine_zone.extent, x0, y0)
        fine_overlap = 0.0
        for x in range(xmin, xmax):
            for y in range(ymin, ymax):
                if (x, y) not in coarse_index:
                    continue
                coarse_zone, coarse_high = coarse_index[x, y]
                overlap = fine_zone.intersect(coarse_zone, 4).area
                fine_overlap += overlap
                for i in range(len(SCENARIOS)):
                    area_fine[i] += overlap if fine_high[i] else 0.0
                    area_coarse[i] += overlap if coarse_high[i] else 0.0
                    area_both[i] += overlap if fine_high[i] and coarse_high[i] else 0.0
        if fine_overlap > fine_zone.area + AREA_TOL:
            raise RuntimeError("250 m cells counted the same comparison area more than once")
        common += fine_overlap
    if not (0 < common <= min(sum(row[2].area for row in fine),
                              sum(row[2].area for row in coarse)) + AREA_TOL):
        raise RuntimeError("Unexpected common scored area")

    records = []
    for i, name in enumerate(SCENARIOS):
        a, b, both = area_fine[i], area_coarse[i], area_both[i]
        union = a + b - both
        if not (0.0 <= both <= min(a, b) <= union <= common + AREA_TOL):
            raise RuntimeError("Incorrect high-priority spatial overlap")
        records.append((name, len(fine), len(coarse), common / 10000.0, a / 10000.0,
                        b / 10000.0, both / 10000.0, 100.0 * both / union if union else None))
    path = make_table(stage, COMPARISON, COMPARISON_FIELDS, records)
    with arcpy.da.SearchCursor(path, [field[0] for field in COMPARISON_FIELDS]) as rows:
        if sorted(tuple(row) for row in rows) != sorted(records):
            raise RuntimeError("Saved comparison results differ")
    print(json.dumps([dict(zip([field[0] for field in COMPARISON_FIELDS], row))
                      for row in records], sort_keys=True))


def stored_rows(path):
    fields = sorted(field.name for field in arcpy.ListFields(path)
                    if field.type not in ("OID", "Geometry"))
    geometry = arcpy.Describe(path).dataType == "FeatureClass"
    if geometry:
        fields.append("SHAPE@WKB")
    with arcpy.da.SearchCursor(path, fields) as cursor:
        rows = [tuple(row[:-1]) + (str(row[-1]),) if geometry else tuple(row) for row in cursor]
    return set(rows), len(rows)


def publish(stage):
    for name in PUBLISHED:
        source = os.path.join(stage, name)
        target = os.path.join(GDB, name)
        if not arcpy.Exists(target):
            arcpy.Copy_management(source, target)
        if stored_rows(source) != stored_rows(target):
            raise RuntimeError("Published data differ from verified results: " + name)
    for name in (CENTERS, GRID, OUTPUT):
        add_to_map(os.path.join(GDB, name))
    print("Verified %d datasets copied into Recovery_Working.gdb" % len(PUBLISHED))


def verify_map():
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    layers = local_layers(document, frame)
    if not document.relativePaths:
        raise RuntimeError("The map no longer uses relative paths")
    for name in (GRID, CENTERS, OUTPUT):
        target = path_key(os.path.join(GDB, name))
        matches = [layer for layer in layers if layer.supports("DATASOURCE")
                   and path_key(layer.dataSource) == target]
        if len(matches) != 1 or not matches[0].longName.startswith("02_Study_Area_Clipped_Data\\"):
            raise RuntimeError("Expected one local map layer: " + name)
    print("Verified the 250 m analysis and centers in the local map group")


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "verify_map":
        verify_map()
    else:
        {"compare": compare, "publish": publish}[action](sys.argv[2])
