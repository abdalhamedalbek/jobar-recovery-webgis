from __future__ import print_function

import json
import math
import os
import sys

import arcpy
import numpy

from build_damage_indicator import GDB, MAP
from build_health_access_indicator import validate as health_records
from build_normalized_indicators import add_to_map, local_layers, path_key
from build_population_indicator import grid_records
from build_recovery_priority import (
    EQUAL_WEIGHT, OUTPUT as PRIORITY_GRID, RANK, RESULT_FIELDS, SCORE, normalization_rows,
)


SOURCE = os.path.join(GDB, PRIORITY_GRID)
OUTPUT = "Grid_100m_Priority_Sensitivity"
RUNS_TABLE = "Sensitivity_100m_Weights"
RUN_COUNT = 1000
SEED = 20261204
MIN_WEIGHT = 0.15
MAX_WEIGHT = 0.60
TOP_SHARE = 0.20
SCENARIOS = (
    ("Baseline", (EQUAL_WEIGHT, EQUAL_WEIGHT, EQUAL_WEIGHT)),
    ("Damage focus", (0.60, 0.25, 0.15)),
    ("Health access focus", (0.30, 0.25, 0.45)),
)
FIELDS = (
    ("DamageFocus_Score", "DOUBLE", "Recovery score, damage-focused weights"),
    ("DamageFocus_Rank", "LONG", "Rank, damage-focused weights"),
    ("HealthFocus_Score", "DOUBLE", "Recovery score, health access-focused weights"),
    ("HealthFocus_Rank", "LONG", "Rank, health access-focused weights"),
    ("MC_Top20_Count", "LONG", "Runs in the highest-ranked 20 percent (out of 1000)"),
    ("MC_Top20_Pct", "DOUBLE", "Percentage of runs in the highest-ranked 20 percent"),
)
FIELD_NAMES = [field[0] for field in FIELDS]
RUN_FIELDS = (
    ("RunID", "TEXT", 20),
    ("Scenario", "TEXT", 32),
    ("DamageWt", "DOUBLE", None),
    ("PopulationWt", "DOUBLE", None),
    ("HealthGapWt", "DOUBLE", None),
    ("TopCount", "LONG", None),
    ("TotalScored", "LONG", None),
    ("RandomSeed", "LONG", None),
)
RUN_NAMES = [field[0] for field in RUN_FIELDS]


def by_cell(path, fields):
    with arcpy.da.SearchCursor(path, ["CellID"] + list(fields)) as rows:
        return {row[0]: tuple(row[1:]) for row in rows}


def weight_draws():
    rng = numpy.random.RandomState(SEED)
    # A uniform draw on the three-component simplex, restricted to the declared bounds.
    selected = []
    while len(selected) < RUN_COUNT:
        candidates = rng.dirichlet([1.0, 1.0, 1.0], RUN_COUNT)
        valid = numpy.all((candidates >= MIN_WEIGHT) & (candidates <= MAX_WEIGHT), axis=1)
        selected.extend(tuple(float(value) for value in weight) for weight in candidates[valid])
    return selected[:RUN_COUNT]


def rank_with_weights(values, weights):
    if abs(math.fsum(weights) - 1.0) > 1e-12:
        raise RuntimeError("Scenario weights do not sum to one")
    scores = numpy.sum(values * weights, axis=1)
    # Ascending CellID breaks any exact tie at the selection cutoff.
    order = numpy.argsort(-scores, kind="mergesort")
    ranks = numpy.empty(len(order), dtype=numpy.int64)
    ranks[order] = numpy.arange(1, len(order) + 1)
    return scores, ranks, order


def measure(input_grid=SOURCE):
    source = normalization_rows(input_grid)
    baseline = by_cell(input_grid, (SCORE, RANK))
    ids = sorted(cell_id for cell_id, row in source.items() if row[-1] == 1)
    if not ids or set(baseline) != set(source):
        raise RuntimeError("The baseline grid is incomplete")
    if any(baseline[cell_id] != (None, None) for cell_id in source if source[cell_id][-1] == 0):
        raise RuntimeError("Incomplete cells unexpectedly have a baseline score")
    values = numpy.array([source[cell_id][:-1] for cell_id in ids], dtype=numpy.float64)
    top_count = int(math.ceil(TOP_SHARE * len(ids)))

    fixed = [rank_with_weights(values, weights) for _, weights in SCENARIOS]
    if any(abs(float(fixed[0][0][i]) - baseline[cell_id][0]) > 1e-12
           or int(fixed[0][1][i]) != baseline[cell_id][1] for i, cell_id in enumerate(ids)):
        raise RuntimeError("Recomputed equal-weight results differ from the saved baseline")

    rows = {
        "S%d" % i: (name,) + weights + (top_count, len(ids), None)
        for i, (name, weights) in enumerate(SCENARIOS, 1)
    }
    frequency = numpy.zeros(len(ids), dtype=numpy.int64)
    for run, weights in enumerate(weight_draws(), 1):
        _, _, order = rank_with_weights(values, weights)
        frequency[order[:top_count]] += 1
        rows["MC%04d" % run] = ("Monte Carlo",) + weights + (top_count, len(ids), SEED)
    if int(frequency.sum()) != RUN_COUNT * top_count:
        raise RuntimeError("The total number of top-group appearances did not reconcile")

    results = {cell_id: (None,) * len(FIELD_NAMES) for cell_id in source}
    for i, cell_id in enumerate(ids):
        damage, health = fixed[1], fixed[2]
        count = int(frequency[i])
        results[cell_id] = (float(damage[0][i]), int(damage[1][i]),
                            float(health[0][i]), int(health[1][i]),
                            count, 100.0 * count / RUN_COUNT)
    top_sets = [set(order[:top_count]) for _, _, order in fixed]
    base_top_id = ids[int(fixed[0][2][0])]
    summary = {
        "scored_cells": len(ids),
        "incomplete_cells": len(source) - len(ids),
        "top_cells_per_run": top_count,
        "in_at_least_one_simulated_top_group": int(numpy.count_nonzero(frequency)),
        "in_every_simulated_top_group": int(numpy.count_nonzero(frequency == RUN_COUNT)),
        "in_at_least_80_pct": int(numpy.count_nonzero(frequency >= 0.8 * RUN_COUNT)),
        "baseline_overlap_damage_focus": len(top_sets[0] & top_sets[1]),
        "baseline_overlap_health_focus": len(top_sets[0] & top_sets[2]),
        "all_three_fixed_top_groups": len(set.intersection(*top_sets)),
        "baseline_first_cell": base_top_id,
        "baseline_first_cell_changed_ranks": [results[base_top_id][i] for i in (1, 3)],
        "baseline_first_cell_top_frequency_pct": results[base_top_id][-1],
    }
    return results, rows, summary


def validate(output, table, expected, run_weights):
    if arcpy.Describe(output).spatialReference.factoryCode != 32637:
        raise RuntimeError("The sensitivity grid has an unexpected coordinate system")
    if grid_records(output, includes_population=True) != grid_records(SOURCE, includes_population=True):
        raise RuntimeError("Damage, population, or grid geometry changed")
    if health_records(output) != health_records(SOURCE):
        raise RuntimeError("Health access values changed")
    if normalization_rows(output) != normalization_rows(SOURCE):
        raise RuntimeError("Normalized indicators changed")
    if by_cell(output, RESULT_FIELDS) != by_cell(SOURCE, RESULT_FIELDS):
        raise RuntimeError("Stored baseline scores or ranks changed")
    if by_cell(output, FIELD_NAMES) != expected:
        raise RuntimeError("Saved scenario results differ from the sensitivity calculation")
    with arcpy.da.SearchCursor(table, RUN_NAMES) as rows:
        saved_weights = {row[0]: tuple(row[1:]) for row in rows}
    if saved_weights != run_weights or int(arcpy.GetCount_management(table).getOutput(0)) != len(run_weights):
        raise RuntimeError("Saved scenario weights differ from the sensitivity calculation")


def build(stage):
    results, run_weights, summary = measure()
    parent, name = os.path.split(stage)
    arcpy.CreateFileGDB_management(parent, name)
    output = os.path.join(stage, OUTPUT)
    table = os.path.join(stage, RUNS_TABLE)
    arcpy.Copy_management(SOURCE, output)
    for name, kind, alias in FIELDS:
        arcpy.AddField_management(output, name, kind, field_alias=alias)
    with arcpy.da.UpdateCursor(output, ["CellID"] + FIELD_NAMES) as rows:
        for row in rows:
            rows.updateRow((row[0],) + results[row[0]])

    arcpy.CreateTable_management(stage, RUNS_TABLE)
    for name, kind, length in RUN_FIELDS:
        options = {"field_length": length} if length else {}
        arcpy.AddField_management(table, name, kind, **options)
    with arcpy.da.InsertCursor(table, RUN_NAMES) as rows:
        for key in sorted(run_weights):
            rows.insertRow((key,) + run_weights[key])
    validate(output, table, results, run_weights)
    print(json.dumps(summary, sort_keys=True))


def publish(stage):
    for name in (OUTPUT, RUNS_TABLE):
        target = os.path.join(GDB, name)
        if not arcpy.Exists(target):
            arcpy.Copy_management(os.path.join(stage, name), target)
    results, weights, _ = measure()
    validate(os.path.join(GDB, OUTPUT), os.path.join(GDB, RUNS_TABLE), results, weights)
    print("Verified the sensitivity results and the 1003 weight records")
    add_to_map(os.path.join(GDB, OUTPUT))


def verify_map():
    target = path_key(os.path.join(GDB, OUTPUT))
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    matches = [layer for layer in local_layers(document, frame)
               if layer.supports("DATASOURCE") and path_key(layer.dataSource) == target]
    if len(matches) != 1 or not matches[0].longName.startswith("02_Study_Area_Clipped_Data\\"):
        raise RuntimeError("Expected one sensitivity results layer in the study-area group")
    print("Verified in map: " + matches[0].longName)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "verify_map":
        verify_map()
    else:
        {"build": build, "publish": publish}[action](sys.argv[2])
