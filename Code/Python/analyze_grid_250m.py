from __future__ import print_function

import json
import math
import os
import sys
from collections import Counter, defaultdict

import arcpy

import build_health_access_indicator as health
import build_normalized_indicators as normalization
import build_priority_sensitivity as sensitivity
import build_recovery_priority as priority
from build_damage_indicator import CLASSES, DAMAGE, GDB, TOTAL_FIELD, VALUE_FIELDS
from build_grid_250m import AREA_TOL, CENTERS, GRID, rectangle, study_mask
from build_population_indicator import NODATA_FIELD, POP_FIELD, WORLDPOP


OUTPUT = "Grid_250m_Priority_Sensitivity"
NORM_TABLE = "Norm_250m_Reference"
RUNS_TABLE = "Sensitivity_250m_Weights"
POP_COVER = "Pop2025_CovPct"
POP_OBSERVED = "Pop2025_Observed"


def add_fields(path, schema):
    for name, kind, length, alias in schema:
        options = {}
        if length:
            options["field_length"] = length
        if alias:
            options["field_alias"] = alias
        arcpy.AddField_management(path, name, kind, **options)


def make_table(stage, name, fields, records):
    path = os.path.join(stage, name)
    arcpy.CreateTable_management(stage, name)
    add_fields(path, [tuple(row) + (None,) for row in fields])
    with arcpy.da.InsertCursor(path, [row[0] for row in fields]) as rows:
        for record in records:
            rows.insertRow(record)
    return path


def damage_by_cell(stage, grid):
    join = os.path.join(stage, "Damage_Grid250_Check")
    arcpy.SpatialJoin_analysis(DAMAGE, grid, join, "JOIN_ONE_TO_MANY", "KEEP_ALL",
                               match_option="INTERSECT")
    with arcpy.da.SearchCursor(grid, ["OID@", "CellID"]) as rows:
        ids = dict(rows)
    with arcpy.da.SearchCursor(DAMAGE, ["OID@", "DmgCls"]) as rows:
        source = dict(rows)
    matches = defaultdict(set)
    seen = set()
    with arcpy.da.SearchCursor(join, ["TARGET_FID", "JOIN_FID"]) as rows:
        for damage_id, grid_id in rows:
            seen.add(damage_id)
            if grid_id != -1:
                matches[damage_id].add(ids[grid_id])
    if seen != set(source):
        raise RuntimeError("The damage join did not account for all input records")
    counts = defaultdict(Counter)
    for damage_id, cell_ids in matches.items():
        counts[min(cell_ids)][source[damage_id]] += 1
    records = {}
    for cell_id in ids.values():
        values = tuple(counts[cell_id][category] for category, _, _ in CLASSES)
        records[cell_id] = values + (sum(values),)
    assigned = sum(row[-1] for row in records.values())
    if assigned != len(matches) or assigned + len(set(source) - set(matches)) != len(source):
        raise RuntimeError("Damage counts do not reconcile")
    print(json.dumps({"damage_input": len(source), "damage_assigned": assigned,
                      "damage_unmatched": len(source) - assigned,
                      "damage_counts_by_field": dict(zip(VALUE_FIELDS, map(sum, zip(*records.values()))))}))
    return records


def population_by_cell(grid):
    raster = arcpy.Raster(WORLDPOP)
    if (raster.bandCount != 1 or raster.spatialReference.factoryCode != 32637
            or abs(raster.meanCellWidth - 100.0) > 1e-7 or abs(raster.meanCellHeight - 100.0) > 1e-7):
        raise RuntimeError("WorldPop must be one aligned 100 m UTM raster")
    pixels = arcpy.RasterToNumPyArray(raster, nodata_to_value=-1)
    mask = study_mask()
    x0, y0 = raster.extent.XMin, raster.extent.YMin
    population = {}
    rectangles = {}
    valid_area_total = 0.0
    study_area_total = 0.0
    with arcpy.da.SearchCursor(grid, ["CellID", "StudyArea_m2", "SHAPE@"]) as rows:
        for cell_id, area, geometry in rows:
            zone = geometry.intersect(mask, 4)
            extent = zone.extent
            xmin = max(0, int(math.floor((extent.XMin - x0) / 100.0)))
            xmax = min(raster.width, int(math.ceil((extent.XMax - x0) / 100.0)))
            ymin = max(0, int(math.floor((extent.YMin - y0) / 100.0)))
            ymax = min(raster.height, int(math.ceil((extent.YMax - y0) / 100.0)))
            mass = 0.0
            valid_area = 0.0
            for i in range(xmin, xmax):
                for j in range(ymin, ymax):
                    value = float(pixels[raster.height - 1 - j, i])
                    if value == -1:
                        continue
                    if math.isnan(value) or math.isinf(value) or value < 0:
                        raise RuntimeError("Unexpected WorldPop pixel value")
                    if (i, j) not in rectangles:
                        rectangles[i, j] = rectangle(x0 + i * 100.0, y0 + j * 100.0, 100.0)
                    overlap = zone.intersect(rectangles[i, j], 4).area
                    valid_area += overlap
                    mass += value * overlap / 10000.0
            if valid_area > area + AREA_TOL:
                raise RuntimeError("Population overlap exceeds the study area for " + cell_id)
            missing = int(area - valid_area > AREA_TOL)
            valid_area_total += min(area, valid_area)
            study_area_total += area
            population[cell_id] = (None if missing else mass, missing,
                                   100.0 * min(1.0, valid_area / area),
                                   mass if valid_area > 0 else None)
    print(json.dumps({"population_full_cells": sum(not row[1] for row in population.values()),
                      "population_incomplete_cells": sum(row[1] for row in population.values()),
                      "population_coverage_pct_by_area": 100.0 * valid_area_total / study_area_total}))
    return population


def write_cell_values(path, fields, records):
    with arcpy.da.UpdateCursor(path, ["CellID"] + list(fields)) as rows:
        for row in rows:
            rows.updateRow((row[0],) + records[row[0]])
    if sensitivity.by_cell(path, fields) != records:
        raise RuntimeError("Saved field values differ: " + ", ".join(fields))


def indicators(stage):
    grid = os.path.join(stage, GRID)
    centers = os.path.join(stage, CENTERS)
    output = os.path.join(stage, OUTPUT)
    damage = damage_by_cell(stage, grid)
    population = population_by_cell(grid)
    arcpy.Copy_management(grid, output)
    schema = [(field, "LONG", None, alias) for _, field, alias in CLASSES]
    schema.extend((
        (TOTAL_FIELD, "LONG", None, "Total recorded building damage"),
        (POP_FIELD, "DOUBLE", None, "WorldPop 2025 estimated residents in study area"),
        (NODATA_FIELD, "SHORT", None, "Population coverage incomplete (1 = yes)"),
        (POP_COVER, "DOUBLE", None, "Study area with valid WorldPop pixels (percent)"),
        (POP_OBSERVED, "DOUBLE", None, "Population estimate for portion with valid pixels"),
    ))
    add_fields(output, schema)
    write_cell_values(output, VALUE_FIELDS, damage)
    write_cell_values(output, [POP_FIELD, NODATA_FIELD, POP_COVER, POP_OBSERVED], population)
    access = health.route_cells(output, centers)
    add_fields(output, health.FIELDS)
    write_cell_values(output, health.FIELD_NAMES, access)
    print("Verified damage, population coverage, and health access on the 250 m grid")


def score(stage):
    output = os.path.join(stage, OUTPUT)
    source_values, references = normalization.inputs_and_scale(output)
    normalized = normalization.normalized_rows(source_values, references)
    add_fields(output, [(name, "DOUBLE", None, description + " (0 to 1)")
                        for _, name, description in normalization.CRITERIA] +
                       [(normalization.READY, "SHORT", None, "All three criteria available (1 = yes)")])
    write_cell_values(output, normalization.FIELDS + [normalization.READY], normalized)
    make_table(stage, NORM_TABLE, normalization.REFERENCE_FIELDS,
               [references[name] for name in normalization.FIELDS])
    results = priority.expected_results(normalized)
    add_fields(output, [(name, "DOUBLE", None, None) for name in priority.CONTRIBUTIONS] +
                       [(priority.SCORE, "DOUBLE", None, "Recovery priority score (0 to 1)"),
                        (priority.RANK, "LONG", None, "Recovery priority rank (1 = highest)")])
    write_cell_values(output, priority.RESULT_FIELDS, results)
    stability, weights, summary = sensitivity.measure(output)
    with arcpy.da.SearchCursor(os.path.join(GDB, sensitivity.RUNS_TABLE),
                               sensitivity.RUN_NAMES[:5]) as rows:
        weights_100m = {row[0]: tuple(row[1:]) for row in rows}
    if weights_100m != {key: row[:4] for key, row in weights.items()}:
        raise RuntimeError("The 250 m tests did not use the same weights as the 100 m tests")
    add_fields(output, [(name, kind, None, alias) for name, kind, alias in sensitivity.FIELDS])
    write_cell_values(output, sensitivity.FIELD_NAMES, stability)
    make_table(stage, RUNS_TABLE, sensitivity.RUN_FIELDS,
               [(key,) + weights[key] for key in sorted(weights)])
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    action, stage = sys.argv[1:]
    {"indicators": indicators, "score": score}[action](stage)
