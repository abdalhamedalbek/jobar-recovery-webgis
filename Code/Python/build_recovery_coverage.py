from __future__ import print_function

import json
import math
import os
import sys
from collections import Counter

import arcpy

from analyze_grid_250m import OUTPUT as COARSE, add_fields, make_table
from build_damage_indicator import GDB, MAP, PROJECT
from build_grid_250m import AREA_TOL, study_mask
from build_normalized_indicators import READY, local_layers, path_key
from build_priority_sensitivity import OUTPUT as FINE
from build_recovery_priority import CONTRIBUTIONS, RANK, SCORE
from compare_grid_scales import stored_rows
from reveal_grid_250m_stages import PARENT, render, user_fields


SOURCE = os.path.join(GDB, FINE)
GRID = "Grid_100m_Recovery_Coverage"
SUMMARY = "Recovery_Coverage_Summary"
EXAMPLES = "Recovery_Coverage_Examples"
GRID_250 = "Grid_250m_Recovery_Coverage"
SUMMARY_250 = "Recovery_Coverage_Summary_250m"
EXAMPLES_250 = "Recovery_Coverage_Examples_250m"
GROUP = "05_Recovery_Coverage_Scenarios"
CONTEXT = "Study area context"
TARGETS = (10, 20, 30, 100)
NEW_FIELDS = (
    ("CoverageEligible", "SHORT", None, "Eligible for modeled recovery intervention"),
    ("CoverageStatus", "TEXT", 40, "Basis for coverage eligibility"),
    ("CoverageOrder", "LONG", None, "Intervention order among eligible damaged areas"),
    ("CoveredThrough_ha", "DOUBLE", None, "Cumulative eligible intervention area through this cell (ha)"),
    ("CoverageRequiredPct", "DOUBLE", None, "Minimum coverage scenario including this cell (percent)"),
    ("FirstScenarioPct", "SHORT", None, "First of the saved scenarios including this cell (percent)"),
    ("MainDriver", "TEXT", 24, "Largest contribution to baseline priority"),
)
NEW_NAMES = [item[0] for item in NEW_FIELDS]
SUMMARY_FIELDS = (
    ("TargetPct", "SHORT", None),
    ("ActualPct", "DOUBLE", None),
    ("Target_ha", "DOUBLE", None),
    ("Selected_ha", "DOUBLE", None),
    ("SelectedCells", "LONG", None),
    ("NewCells", "LONG", None),
    ("DamageRecords", "LONG", None),
    ("EligibleCells", "LONG", None),
    ("Eligible_ha", "DOUBLE", None),
)
EXAMPLE_FIELDS = (
    ("CaseName", "TEXT", 38),
    ("CellID", "TEXT", 24),
    ("Area_ha", "DOUBLE", None),
    ("DamageRecords", "LONG", None),
    ("Pop2025_Est", "DOUBLE", None),
    ("HealthDist_m", "DOUBLE", None),
    ("DamagePart", "DOUBLE", None),
    ("PopulationPart", "DOUBLE", None),
    ("HealthAccessPart", "DOUBLE", None),
    ("PriorityScore", "DOUBLE", None),
    ("PriorityRank", "LONG", None),
    ("MainDriver", "TEXT", 24),
    ("CoverageOrder", "LONG", None),
    ("CoverageRequiredPct", "DOUBLE", None),
    ("Top20_100m_Pct", "DOUBLE", None),
    ("Match250m_CellID", "TEXT", 24),
    ("Match250m_OverlapPct", "DOUBLE", None),
    ("Match250m_PriorityRank", "LONG", None),
    ("Top20_250m_Pct", "DOUBLE", None),
    ("CoverageStatus", "TEXT", 40),
)
RAW_FIELDS = ["Dmg_Total", "Pop2025_Est", "HealthDist_m"] + list(CONTRIBUTIONS) + [
    SCORE, RANK, "MC_Top20_Pct", READY, "StudyArea_m2",
]
DRIVERS = ("Recorded building damage", "Estimated population", "Health access gap")


def eligibility(damage, ready):
    if damage > 0:
        return "Eligible" if ready else "Damaged with missing indicators"
    return "No recorded damage"


def greatest_contribution(values):
    if None in values:
        return None
    high = max(values)
    labels = [label for label, value in zip(DRIVERS, values) if value == high]
    return labels[0] if len(labels) == 1 else "Tied drivers"


def load_cells(source=SOURCE):
    mask = study_mask()
    cells = {}
    with arcpy.da.SearchCursor(source, ["CellID", "SHAPE@"] + RAW_FIELDS) as rows:
        for row in rows:
            cell_id, square = row[:2]
            if not cell_id or cell_id in cells:
                raise RuntimeError("Missing or duplicated CellID")
            clipped = square.intersect(mask, 4)
            if clipped.area <= 0 or abs(clipped.area - row[-1]) > AREA_TOL:
                raise RuntimeError("Unexpected eligible study-area geometry at " + cell_id)
            damage, pop, distance, dmg_part, pop_part, health_part, score, rank, _, ready, _ = row[2:]
            if (ready != int(pop is not None and distance is not None)
                    or (score is not None) != bool(ready) or (rank is not None) != bool(ready)):
                raise RuntimeError("Incomplete input or score inconsistency at " + cell_id)
            contributions = (dmg_part, pop_part, health_part)
            if ready and (None in contributions or abs(math.fsum(contributions) - score) > 1e-12):
                raise RuntimeError("The three contributions do not explain the score at " + cell_id)
            cells[cell_id] = (clipped, tuple(row[2:]), eligibility(damage, ready),
                              greatest_contribution(contributions))
    return cells, mask


def rollout(cells):
    order = sorted((cell_id for cell_id, cell in cells.items() if cell[2] == "Eligible"),
                   key=lambda cell_id: (cells[cell_id][1][7], cell_id))
    if not order:
        raise RuntimeError("There are no eligible damaged cells")
    denominator = math.fsum(cells[cell_id][0].area for cell_id in order)
    result = {cell_id: (0, cell[2], None, None, None, None, cell[3]) for cell_id, cell in cells.items()}
    cumulative = 0.0
    for i, cell_id in enumerate(order, 1):
        cumulative += cells[cell_id][0].area
        percent = 100.0 * cumulative / denominator if i < len(order) else 100.0
        first_scenario = next(target for target in TARGETS if percent <= target)
        result[cell_id] = (1, "Eligible", i, cumulative / 10000.0, percent,
                           first_scenario, cells[cell_id][3])
    if abs(cumulative - denominator) > AREA_TOL:
        raise RuntimeError("Cumulative intervention area did not reconcile")

    reports = []
    previous = set()
    for target in TARGETS:
        eligible = [cell_id for cell_id in order if result[cell_id][4] <= target]
        selected = set(eligible)
        area = math.fsum(cells[cell_id][0].area for cell_id in eligible)
        limit = denominator * target / 100.0
        if (eligible != order[:len(eligible)] or not previous.issubset(selected)
                or area > limit + 1e-6):
            raise RuntimeError("A scenario violated the priority order, nesting, or area limit")
        if len(eligible) < len(order) and area + cells[order[len(eligible)]][0].area <= limit - 1e-6:
            raise RuntimeError("A whole cell was left out despite available coverage area")
        reports.append((target, 100.0 * area / denominator, limit / 10000.0, area / 10000.0,
                        len(selected), len(selected - previous),
                        sum(cells[cell_id][1][0] for cell_id in selected),
                        len(order), denominator / 10000.0))
        previous = selected
    if previous != set(order):
        raise RuntimeError("The 100 percent scenario did not cover all eligible areas")
    return result, reports, order


def explanation_cases(cells, mask, result, order, other_grid=COARSE):
    candidates = []
    with arcpy.da.SearchCursor(os.path.join(GDB, other_grid),
                               ["CellID", "SHAPE@", RANK, "MC_Top20_Pct"]) as rows:
        for cell_id, square, rank, robustness in rows:
            candidates.append((cell_id, square.intersect(mask, 4), rank, robustness))
    cases = [
        ("Highest ranked eligible area", order[0]),
        ("Added in the 20 percent scenario", next(key for key in order if result[key][5] == 20)),
        ("Added in the 30 percent scenario", next(key for key in order if result[key][5] == 30)),
        ("Middle of the eligible ranking", order[len(order) // 2]),
        ("Lowest ranked eligible area", order[-1]),
    ]
    incomplete = [(cell[1][0], cell_id) for cell_id, cell in cells.items()
                  if cell[2] == "Damaged with missing indicators"]
    if incomplete:
        cases.append(("Damaged area with missing data", max(incomplete)[1]))

    rows = []
    for name, cell_id in cases:
        zone, source, status, driver = cells[cell_id]
        overlaps = []
        for coarse_id, coarse_zone, rank, value in candidates:
            if not zone.disjoint(coarse_zone):
                area = zone.intersect(coarse_zone, 4).area
                if area > AREA_TOL:
                    overlaps.append((area, coarse_id, rank, value))
        coarse_match = (None, None, None, None)
        if overlaps:
            area, coarse_id, rank, value = max(overlaps, key=lambda row: (row[0], row[1]))
            coarse_match = (coarse_id, 100.0 * min(area, zone.area) / zone.area, rank, value)
        rows.append((name, cell_id, zone.area / 10000.0) + source[:8] +
                    (driver, result[cell_id][2], result[cell_id][4], source[8]) +
                    coarse_match + (status,))
    return rows


def build(stage, coarse=False):
    cells, mask = load_cells(os.path.join(GDB, COARSE) if coarse else SOURCE)
    result, summary, order = rollout(cells)
    examples = explanation_cases(cells, mask, result, order, FINE if coarse else COARSE)
    grid_name, summary_name, examples_name = (
        (GRID_250, SUMMARY_250, EXAMPLES_250) if coarse else (GRID, SUMMARY, EXAMPLES)
    )
    example_fields = EXAMPLE_FIELDS
    if coarse:
        swap = {
            "Top20_100m_Pct": "Top20_250m_Pct",
            "Top20_250m_Pct": "Top20_100m_Pct",
            "Match250m_CellID": "Match100m_CellID",
            "Match250m_OverlapPct": "Match100m_OverlapPct",
            "Match250m_PriorityRank": "Match100m_PriorityRank",
        }
        example_fields = [(swap.get(name, name), kind, length) for name, kind, length in EXAMPLE_FIELDS]
    folder, name = os.path.split(stage)
    arcpy.CreateFileGDB_management(folder, name)
    grid = os.path.join(stage, grid_name)
    arcpy.Copy_management(os.path.join(GDB, COARSE) if coarse else SOURCE, grid)
    add_fields(grid, NEW_FIELDS)
    with arcpy.da.UpdateCursor(grid, ["CellID", "SHAPE@"] + NEW_NAMES) as rows:
        for row in rows:
            cell_id = row[0]
            rows.updateRow((cell_id, cells[cell_id][0]) + result[cell_id])
    summary_path = make_table(stage, summary_name, SUMMARY_FIELDS, summary)
    examples_path = make_table(stage, examples_name, example_fields, examples)

    with arcpy.da.SearchCursor(grid, ["CellID", "SHAPE@AREA"] + NEW_NAMES + RAW_FIELDS) as rows:
        checked = set()
        for row in rows:
            cell_id, area = row[:2]
            if (cell_id in checked or abs(area - cells[cell_id][0].area) > AREA_TOL
                    or tuple(row[2:2 + len(NEW_NAMES)]) != result[cell_id]
                    or tuple(row[2 + len(NEW_NAMES):]) != cells[cell_id][1]):
                raise RuntimeError("Unexpected saved intervention geometry or data at " + cell_id)
            checked.add(cell_id)
    if checked != set(cells):
        raise RuntimeError("The output has missing or extra cells")
    for path, fields, expected in ((summary_path, SUMMARY_FIELDS, summary),
                                   (examples_path, example_fields, examples)):
        with arcpy.da.SearchCursor(path, [field[0] for field in fields]) as rows:
            if sorted(tuple(row) for row in rows) != sorted(expected):
                raise RuntimeError("A saved coverage table differs from its inputs")

    print(json.dumps({
        "eligibility": Counter(cell[2] for cell in cells.values()),
        "damage_records_ineligible": sum(cell[1][0] for cell in cells.values() if cell[2] != "Eligible"),
        "scenarios": [dict(zip([field[0] for field in SUMMARY_FIELDS], row)) for row in summary],
        "examples": [dict(zip([field[0] for field in example_fields], row)) for row in examples],
    }, sort_keys=True))


def scenario_name(target):
    return "Intervention coverage %d%%" % target


def scenario_query(target):
    return "CoverageEligible = 1 AND CoverageRequiredPct <= %d" % target


def configure_map(stage):
    os.chdir(PROJECT)
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    layers = local_layers(document, frame)
    parent, = [layer for layer in layers if layer.longName == PARENT and layer.isGroupLayer]
    group_path = PARENT + "\\" + GROUP
    if any(layer.longName == group_path for layer in layers):
        raise RuntimeError("The coverage group has already been added")
    source_group, = [layer for layer in layers if layer.longName == PARENT + "\\NoData"]
    source_style, = [layer for layer in layers if layer.name == "Grid_250m_Recovery_Priority"]
    template = os.path.join(os.path.dirname(stage), "Coverage_Group_Template.lyr")
    source_group.saveACopy(template)
    new_group = arcpy.mapping.Layer(template)
    new_group.name = GROUP
    arcpy.mapping.AddLayerToGroup(frame, parent, new_group, "TOP")
    group, = [layer for layer in arcpy.mapping.ListLayers(document, "", frame)
              if layer.longName == group_path and layer.isGroupLayer]
    for child in arcpy.mapping.ListLayers(document, "", frame):
        if child.longName.startswith(group_path + "\\"):
            arcpy.mapping.RemoveLayer(frame, child)
    for target in TARGETS:
        layer = arcpy.mapping.Layer(os.path.join(GDB, GRID))
        layer.name = scenario_name(target)
        layer.visible = target == TARGETS[0]
        arcpy.mapping.AddLayerToGroup(frame, group, layer, "BOTTOM")
    children = [layer for layer in arcpy.mapping.ListLayers(document, "", frame)
                if layer.longName.startswith(group_path + "\\")]
    if [layer.name for layer in children] != [scenario_name(n) for n in TARGETS]:
        raise RuntimeError("Not all four coverage views are available in ArcMap")
    bounds = [0.0, 0.2, 0.4, 0.6, 0.7, 1.0]
    labels = ["0 - 0.20", ">0.20 - 0.40", ">0.40 - 0.60", ">0.60 - 0.70", ">0.70 - 1.00"]
    for target, layer in zip(TARGETS, children):
        render(frame, layer, source_style, SCORE, bounds, labels)
        layer.definitionQuery = scenario_query(target)

    for layer in layers:
        if layer.longName.startswith(PARENT + "\\") and layer.visible and (
                layer.longName.count("\\") == 1 or not layer.isGroupLayer):
            layer.visible = False
    current_tables = set(path_key(table.dataSource)
                         for table in arcpy.mapping.ListTableViews(document, "", frame))
    for name in (SUMMARY, EXAMPLES):
        path = os.path.join(GDB, name)
        if path_key(path) not in current_tables:
            arcpy.mapping.AddTableView(frame, arcpy.mapping.TableView(path))
    group.visible = True
    parent.visible = True
    document.save()


def publish(stage):
    for name in (GRID, SUMMARY, EXAMPLES):
        source = os.path.join(stage, name)
        target = os.path.join(GDB, name)
        if not arcpy.Exists(target):
            arcpy.Copy_management(source, target)
        if name == GRID:
            verify_grid_copy(source, target)
        elif stored_rows(source) != stored_rows(target):
            raise RuntimeError("The copied intervention table differs from the verified file: " + name)
    configure_map(stage)
    print("Verified the recovery coverage grid and both analysis tables in the project geodatabase")


def add_context(stage):
    os.chdir(PROJECT)
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    layers = local_layers(document, frame)
    group_path = PARENT + "\\" + GROUP
    group, = [layer for layer in layers if layer.longName == group_path and layer.isGroupLayer]
    if any(layer.longName == group_path + "\\" + CONTEXT for layer in layers):
        raise RuntimeError("A study-area context layer already exists")
    original, = [layer for layer in layers
                 if layer.longName == PARENT + "\\Study_Area_Mask_UTM37N"]
    template = os.path.join(os.path.dirname(stage), "Coverage_Context_Template.lyr")
    original.saveACopy(template)
    context = arcpy.mapping.Layer(template)
    context.name = CONTEXT
    context.transparency = 90
    context.visible = True
    arcpy.mapping.AddLayerToGroup(frame, group, context, "BOTTOM")
    document.save()


def verify_grid_copy(source, target):
    fields = sorted(user_fields(source))
    if fields != sorted(user_fields(target)):
        raise RuntimeError("The coverage copy has different input or analysis fields")
    cells = {}
    for path in (source, target):
        with arcpy.da.SearchCursor(path, ["CellID", "SHAPE@"] +
                                   [field for field in fields if field != "CellID"]) as rows:
            cells[path] = {row[0]: row[1:] for row in rows}
    a, b = cells[source], cells[target]
    if set(a) != set(b) or any(a[key][1:] != b[key][1:] or not a[key][0].equals(b[key][0]) for key in a):
        raise RuntimeError("The stored coverage cells or attributes differ from the verified grid")


def verify_map():
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    layers = local_layers(document, frame)
    group_path = PARENT + "\\" + GROUP
    children = [layer for layer in layers if layer.longName.startswith(group_path + "\\")]
    context, = [layer for layer in children if layer.name == CONTEXT]
    if (not context.visible or context.transparency != 90 or
            path_key(context.dataSource) != path_key(os.path.join(GDB, "Study_Area_Mask_UTM37N"))):
        raise RuntimeError("Study-area context is missing or obscures the selection")
    views = [layer for layer in children if layer.name != CONTEXT]
    if [layer.name for layer in views] != [scenario_name(target) for target in TARGETS]:
        raise RuntimeError("Missing saved coverage scenario")
    expected_source = path_key(os.path.join(GDB, GRID))
    for target, layer in zip(TARGETS, views):
        if (path_key(layer.dataSource) != expected_source or layer.definitionQuery != scenario_query(target)
                or layer.symbologyType != "GRADUATED_COLORS" or layer.symbology.valueField != SCORE):
            raise RuntimeError("Incorrect saved coverage view: " + layer.name)
    if [layer.name for layer in views if layer.visible] != [scenario_name(TARGETS[0])]:
        raise RuntimeError("The 10 percent scenario is not set as the default map")
    tables = set(path_key(table.dataSource)
                 for table in arcpy.mapping.ListTableViews(document, "", frame))
    if not all(path_key(os.path.join(GDB, name)) in tables for name in (SUMMARY, EXAMPLES)):
        raise RuntimeError("Missing saved scenario summary or explanation table")
    print("Verified the four coverage views and both project-local tables")


def verify_selection(grid_name=GRID, summary_name=SUMMARY):
    grid = os.path.join(GDB, grid_name)
    summary = os.path.join(GDB, summary_name)
    with arcpy.da.SearchCursor(summary, ["TargetPct", "Target_ha", "Selected_ha",
                                         "SelectedCells", "NewCells", "DamageRecords"]) as rows:
        expected = {row[0]: tuple(row[1:]) for row in rows}
    previous = set()
    for target in TARGETS:
        with arcpy.da.SearchCursor(grid, ["CellID", "SHAPE@AREA", "Dmg_Total"],
                                   scenario_query(target)) as rows:
            selected = {cell_id: (area, count) for cell_id, area, count in rows}
        limit, total, count, added, damage = expected[target]
        measured = math.fsum(row[0] for row in selected.values()) / 10000.0
        if (len(selected) != count or len(set(selected) - previous) != added
                or not previous.issubset(selected) or measured > limit + AREA_TOL / 10000.0
                or abs(measured - total) > AREA_TOL / 10000.0
                or sum(row[1] for row in selected.values()) != damage):
            raise RuntimeError("The stored map filter returned unexpected features for %d%%" % target)
        previous = set(selected)
    print("Verified saved filters, areas, damage totals, and nesting: " + grid_name)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "verify_map":
        verify_map()
    elif action == "verify_selection":
        verify_selection()
    elif action == "build_250":
        build(sys.argv[2], coarse=True)
    else:
        {"build": build, "publish": publish, "context": add_context}[action](sys.argv[2])
