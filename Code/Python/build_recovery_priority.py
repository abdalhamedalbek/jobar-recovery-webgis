from __future__ import print_function

import json
import math
import os
import sys

import arcpy

from build_damage_indicator import GDB, MAP
from build_health_access_indicator import validate as health_records
from build_normalized_indicators import (
    FIELDS as NORMALIZED_FIELDS, OUTPUT as NORMALIZED_GRID, READY,
    add_to_map, local_layers, path_key,
)
from build_population_indicator import grid_records


SOURCE = os.path.join(GDB, NORMALIZED_GRID)
OUTPUT = "Grid_100m_Recovery_Priority"
WEIGHTS_TABLE = "Priority_100m_Weights"
CONTRIBUTIONS = ("Damage_Contrib", "Population_Contrib", "HealthGap_Contrib")
SCORE = "Priority_Score"
RANK = "Priority_Rank"
RESULT_FIELDS = list(CONTRIBUTIONS) + [SCORE, RANK]
WEIGHT_FIELDS = ["Scenario", "Indicator", "Weight"]
EQUAL_WEIGHT = 1.0 / len(NORMALIZED_FIELDS)
WEIGHTS = [("Equal weights", indicator, EQUAL_WEIGHT) for indicator in NORMALIZED_FIELDS]


def normalization_rows(path):
    rows_by_id = {}
    with arcpy.da.SearchCursor(path, ["CellID"] + NORMALIZED_FIELDS + [READY]) as rows:
        for row in rows:
            if not row[0] or row[0] in rows_by_id:
                raise RuntimeError("Missing or repeated CellID")
            values = row[1:-1]
            if any(value is not None and not (0.0 <= value <= 1.0) for value in values):
                raise RuntimeError("Invalid normalized value for " + row[0])
            if row[-1] != int(None not in values):
                raise RuntimeError("Completeness flag differs from available criteria for " + row[0])
            rows_by_id[row[0]] = tuple(row[1:])
    return rows_by_id


def expected_results(inputs):
    if abs(math.fsum(row[2] for row in WEIGHTS) - 1.0) > 1e-12:
        raise RuntimeError("Criterion weights must sum to 1")
    output = {}
    rated = []
    for cell_id, row in inputs.items():
        if row[-1] == 0:
            output[cell_id] = (None,) * len(RESULT_FIELDS)
            continue
        values = row[:-1]
        contributions = tuple(value * weight[2] for value, weight in zip(values, WEIGHTS))
        score = math.fsum(contributions)
        rated.append((score, cell_id, contributions))

    if not rated:
        raise RuntimeError("No cells have all three criteria")
    last_score = None
    rank = 0
    for position, (score, cell_id, contributions) in enumerate(
            sorted(rated, key=lambda row: (-row[0], row[1])), 1):
        if score != last_score:
            rank = position
            last_score = score
        output[cell_id] = contributions + (score, rank)
    return output


def validate(output, table, inputs, expected):
    if arcpy.Describe(output).spatialReference.factoryCode != 32637:
        raise RuntimeError("The score grid has an unexpected coordinate system")
    if grid_records(output, includes_population=True) != grid_records(SOURCE, includes_population=True):
        raise RuntimeError("Damage, population, or cell geometry changed")
    if health_records(output) != health_records(SOURCE):
        raise RuntimeError("Health access values changed")
    if normalization_rows(output) != inputs:
        raise RuntimeError("Normalized indicators changed")
    with arcpy.da.SearchCursor(output, ["CellID"] + RESULT_FIELDS) as rows:
        saved = {row[0]: tuple(row[1:]) for row in rows}
    if saved != expected:
        raise RuntimeError("Saved priority scores or rankings differ from the calculation")
    with arcpy.da.SearchCursor(table, WEIGHT_FIELDS) as rows:
        weights = [tuple(row) for row in rows]
    if sorted(weights) != sorted(WEIGHTS):
        raise RuntimeError("Saved weights do not agree with the baseline calculation")


def build(stage):
    inputs = normalization_rows(SOURCE)
    expected = expected_results(inputs)
    parent, name = os.path.split(stage)
    arcpy.CreateFileGDB_management(parent, name)
    output = os.path.join(stage, OUTPUT)
    table = os.path.join(stage, WEIGHTS_TABLE)
    arcpy.Copy_management(SOURCE, output)
    for field, label in zip(CONTRIBUTIONS, ("Damage", "Population", "Health access gap")):
        arcpy.AddField_management(output, field, "DOUBLE", field_alias=label + " contribution")
    arcpy.AddField_management(output, SCORE, "DOUBLE", field_alias="Recovery priority score (0 to 1)")
    arcpy.AddField_management(output, RANK, "LONG", field_alias="Recovery priority rank (1 = highest)")
    with arcpy.da.UpdateCursor(output, ["CellID"] + RESULT_FIELDS) as rows:
        for row in rows:
            rows.updateRow((row[0],) + expected[row[0]])

    arcpy.CreateTable_management(stage, WEIGHTS_TABLE)
    arcpy.AddField_management(table, "Scenario", "TEXT", field_length=40)
    arcpy.AddField_management(table, "Indicator", "TEXT", field_length=32)
    arcpy.AddField_management(table, "Weight", "DOUBLE")
    with arcpy.da.InsertCursor(table, WEIGHT_FIELDS) as rows:
        for weight in WEIGHTS:
            rows.insertRow(weight)
    validate(output, table, inputs, expected)

    rated = [(row[-2], cell_id) for cell_id, row in expected.items() if row[-1] is not None]
    top_score, cell_id = max(rated)
    print(json.dumps({
        "cells_total": len(expected),
        "cells_scored": len(rated),
        "cells_incomplete": len(expected) - len(rated),
        "score_min": min(rated)[0],
        "score_max": top_score,
        "top_cell": cell_id,
        "top_cell_contributions": expected[cell_id][:-2],
        "unique_scores": len(set(score for score, _ in rated)),
        "weights": WEIGHTS,
    }, sort_keys=True))


def verify_data():
    inputs = normalization_rows(SOURCE)
    expected = expected_results(inputs)
    validate(os.path.join(GDB, OUTPUT), os.path.join(GDB, WEIGHTS_TABLE), inputs, expected)
    print("Verified stored scores, ranks, contributions, and baseline weights")


def publish(stage):
    for name in (OUTPUT, WEIGHTS_TABLE):
        target = os.path.join(GDB, name)
        if not arcpy.Exists(target):
            arcpy.Copy_management(os.path.join(stage, name), target)
    verify_data()
    add_to_map(os.path.join(GDB, OUTPUT))


def verify_map():
    grid = os.path.join(GDB, OUTPUT)
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    matches = [layer for layer in local_layers(document, frame)
               if layer.supports("DATASOURCE") and path_key(layer.dataSource) == path_key(grid)]
    if len(matches) != 1 or not matches[0].longName.startswith("02_Study_Area_Clipped_Data\\"):
        raise RuntimeError("Expected one recovery priority layer in the study-area group")
    print("Verified in map: " + matches[0].longName)


if __name__ == "__main__":
    action = sys.argv[1]
    if action in ("build", "publish"):
        {"build": build, "publish": publish}[action](sys.argv[2])
    else:
        {"verify_map": verify_map, "verify_data": verify_data}[action]()
