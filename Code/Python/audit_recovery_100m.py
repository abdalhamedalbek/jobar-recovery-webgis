from __future__ import print_function

import json
import math
import os
from collections import Counter, defaultdict

import arcpy

from build_damage_indicator import DAMAGE, GDB, GRID, MASK, VALUE_FIELDS
from build_damage_indicator import validate as damage_records
from build_health_access_indicator import OUTPUT as HEALTH, route_cells
from build_health_access_indicator import validate as health_records
from build_normalized_indicators import check_project
from build_population_indicator import OUTPUT_NAME as POP, sample_population
from build_population_indicator import validate as population_records
from build_priority_sensitivity import OUTPUT as SENSITIVITY, RUNS_TABLE, measure, validate
from build_recovery_priority import verify_data


def audit_damage():
    known_fields = {"Destroyed": "Dmg_Destroyed", "Severe Damage": "Dmg_Severe",
                    "Moderate Damage": "Dmg_Moderate"}
    result = os.path.join(GDB, "Grid_100m_Damage_2016")
    _, saved = damage_records(result)
    dx = arcpy.Describe(GRID).extent.XMin
    dy = arcpy.Describe(GRID).extent.YMin
    polygons = {}
    with arcpy.da.SearchCursor(GRID, ["CellID", "SHAPE@"]) as rows:
        for cell_id, shape in rows:
            ext = shape.extent
            x = int(round((ext.XMin - dx) / 100.0))
            y = int(round((ext.YMin - dy) / 100.0))
            if (x, y) in polygons or abs(shape.area - 10000.0) > 0.01:
                raise RuntimeError("Unexpected grid geometry")
            polygons[x, y] = (cell_id, shape)
    counts = defaultdict(Counter)
    missed = 0
    with arcpy.da.SearchCursor(DAMAGE, ["DmgCls", "SHAPE@"]) as rows:
        for damage_type, point in rows:
            xy = point.firstPoint
            x = int(math.floor((xy.X - dx) / 100.0))
            y = int(math.floor((xy.Y - dy) / 100.0))
            matches = []
            for i in range(x - 1, x + 2):
                for j in range(y - 1, y + 2):
                    candidate = polygons.get((i, j))
                    if candidate and not candidate[1].disjoint(point):
                        matches.append(candidate[0])
            if matches:
                counts[min(matches)][known_fields[damage_type]] += 1
            else:
                missed += 1
    for cell_id, values in saved.items():
        bins = tuple(counts[cell_id][field] for field in VALUE_FIELDS[:-1])
        if tuple(values) != bins + (sum(bins),):
            raise RuntimeError("Independent 100 m damage check disagrees at " + cell_id)
    print(json.dumps({"damage_assigned": sum(row[-1] for row in saved.values()),
                      "damage_unmatched": missed,
                      "grid_cells": len(saved),
                      "study_polygons": int(arcpy.GetCount_management(MASK).getOutput(0))}))


audit_damage()
if sample_population() != population_records(os.path.join(GDB, POP)):
    raise RuntimeError("Stored 100 m population values differ from source pixels")
if route_cells() != health_records(os.path.join(GDB, HEALTH)):
    raise RuntimeError("Stored 100 m routes differ from recomputed routes")
check_project()
verify_data()
results, weights, summary = measure()
validate(os.path.join(GDB, SENSITIVITY), os.path.join(GDB, RUNS_TABLE), results, weights)
print(json.dumps(summary, sort_keys=True))
print("Passed independent 100 m audit from input indicators to sensitivity")
