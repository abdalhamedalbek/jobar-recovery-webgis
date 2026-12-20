from __future__ import print_function

import json
import math
import os
import sys
from collections import Counter

import arcpy

import build_health_access_indicator as health
import build_normalized_indicators as norm
import build_recovery_priority as priority
from analyze_grid_250m import OUTPUT as COMBINED, POP_COVER, POP_OBSERVED
from analyze_grid_250m import damage_by_cell, population_by_cell
from build_damage_indicator import GDB, MAP, PROJECT, TOTAL_FIELD, VALUE_FIELDS
from build_grid_250m import AREA_FIELDS, BASE_FIELDS, CENTERS, GRID
from build_population_indicator import NODATA_FIELD, POP_FIELD
from build_priority_sensitivity import FIELD_NAMES as SENSITIVITY_FIELDS, by_cell, measure


SOURCE = os.path.join(GDB, COMBINED)
PARENT = "02_Study_Area_Clipped_Data"
GROUP = "250m_Analysis"
DAMAGE = "Grid_250m_Damage_2016"
POPULATION = "Grid_250m_Damage_Pop2025"
ACCESS = "Grid_250m_DmgPop_HealthAccess"
NORMALIZED = "Grid_250m_Indicators_Normalized"
PRIORITY = "Grid_250m_Recovery_Priority"
DAMAGE_BAND = "DamageBand"
PRIORITY_BAND = "PriorityBand"
DAMAGE_LABELS = ["0 (no recorded damage)", "1 - 11", "12 - 24", "25 - 40", "41 or more"]
PRIORITY_LABELS = ["Lowest 20%", "Lower 20%", "Middle 20%", "Higher 20%", "Highest 20%"]

BASE = BASE_FIELDS + AREA_FIELDS
POPFIELDS = [POP_FIELD, NODATA_FIELD, POP_COVER, POP_OBSERVED]
STAGES = (
    (DAMAGE, BASE + VALUE_FIELDS),
    (POPULATION, BASE + VALUE_FIELDS + POPFIELDS),
    (ACCESS, BASE + VALUE_FIELDS + POPFIELDS + health.FIELD_NAMES),
    (NORMALIZED, BASE + VALUE_FIELDS + POPFIELDS + health.FIELD_NAMES + norm.FIELDS + [norm.READY]),
    (PRIORITY, BASE + VALUE_FIELDS + POPFIELDS + health.FIELD_NAMES + norm.FIELDS + [norm.READY]
     + priority.RESULT_FIELDS),
)
DISPLAY_ORDER = (PRIORITY, DAMAGE, COMBINED, NORMALIZED, ACCESS, POPULATION, GRID, CENTERS)


def user_fields(path):
    return [field.name for field in arcpy.ListFields(path)
            if not field.required and field.type not in ("OID", "Geometry")
            and field.name.lower() not in ("shape_area", "shape_length")]


def counts_for(path):
    with arcpy.da.SearchCursor(path, [TOTAL_FIELD]) as rows:
        return [value for value, in rows]


def damage_band(count):
    for cutoff, label in zip([0, 11, 24, 40, float("inf")], DAMAGE_LABELS):
        if count <= cutoff:
            return label


def rank_cutoffs(scored):
    return [int(math.ceil(scored * fraction)) for fraction in (0.2, 0.4, 0.6, 0.8, 1.0)]


def priority_band(rank, cutoffs):
    if rank is None:
        return "No score"
    for cutoff, label in zip(cutoffs, reversed(PRIORITY_LABELS)):
        if rank <= cutoff:
            return label
    raise RuntimeError("Rank out of bounds")


def comparison_fields(path, fields):
    own_fields = user_fields(path)
    expected = set(fields)
    if path.endswith(DAMAGE):
        expected.add(DAMAGE_BAND)
    if path.endswith(PRIORITY):
        expected.add(PRIORITY_BAND)
    if set(own_fields) != expected:
        raise RuntimeError("Unexpected phase fields: " + path)


def row_values(path, fields):
    others = [name for name in fields if name != "CellID"]
    with arcpy.da.SearchCursor(path, ["CellID", "SHAPE@WKB"] + others) as cursor:
        rows = {row[0]: (str(row[1]),) + tuple(row[2:]) for row in cursor}
    if len(rows) != int(arcpy.GetCount_management(path).getOutput(0)):
        raise RuntimeError("Non-unique CellID: " + path)
    return rows


def validate_stage(path, name, fields):
    comparison_fields(path, fields)
    source = row_values(SOURCE, fields)
    if row_values(path, fields) != source:
        raise RuntimeError("A 250 m phase differs from the verified analysis: " + name)
    if arcpy.Describe(path).spatialReference.factoryCode != 32637:
        raise RuntimeError("Unexpected phase coordinate system")
    if name == DAMAGE:
        data = by_cell(path, [TOTAL_FIELD, DAMAGE_BAND])
        if any(label != damage_band(count) for count, label in data.values()):
            raise RuntimeError("Invalid damage bands in the damage-only layer")
    if name == PRIORITY:
        data = by_cell(path, [priority.RANK, PRIORITY_BAND])
        cutoffs = rank_cutoffs(sum(rank is not None for rank, _ in data.values()))
        if any(label != priority_band(rank, cutoffs) for rank, label in data.values()):
            raise RuntimeError("Invalid priority bands in the recovery priority layer")


def build(stage):
    parent, name = os.path.split(stage)
    arcpy.CreateFileGDB_management(parent, name)
    for name, fields in STAGES:
        path = os.path.join(stage, name)
        arcpy.Copy_management(SOURCE, path)
        drop = [field for field in user_fields(path) if field not in fields]
        if drop:
            arcpy.DeleteField_management(path, drop)
        if name == DAMAGE:
            arcpy.AddField_management(path, DAMAGE_BAND, "TEXT", field_length=32,
                                      field_alias="Recorded damage count band")
            with arcpy.da.UpdateCursor(path, [TOTAL_FIELD, DAMAGE_BAND]) as rows:
                for count, _ in rows:
                    rows.updateRow((count, damage_band(count)))
        if name == PRIORITY:
            arcpy.AddField_management(path, PRIORITY_BAND, "TEXT", field_length=24,
                                      field_alias="Recovery priority band")
            ranks = by_cell(path, [priority.RANK])
            cutoffs = rank_cutoffs(sum(rank is not None for rank, in ranks.values()))
            with arcpy.da.UpdateCursor(path, [priority.RANK, PRIORITY_BAND]) as rows:
                for rank, _ in rows:
                    rows.updateRow((rank, priority_band(rank, cutoffs)))
        validate_stage(path, name, fields)
        print("Verified phase: " + name)

    damage = by_cell(os.path.join(stage, DAMAGE), [TOTAL_FIELD, DAMAGE_BAND])
    ranks = by_cell(os.path.join(stage, PRIORITY), [priority.RANK, PRIORITY_BAND])
    print(json.dumps({
        "damage_counts": Counter(band for _, band in damage.values()),
        "damage_records": sum(count for count, _ in damage.values()),
        "max_damage_count": max(count for count, _ in damage.values()),
        "priority_bands": Counter(band for _, band in ranks.values()),
    }, sort_keys=True))


def copy_stages(stage):
    for name, fields in STAGES:
        target = os.path.join(GDB, name)
        if not arcpy.Exists(target):
            arcpy.Copy_management(os.path.join(stage, name), target)
        validate_stage(target, name, fields)
        print("Verified project phase: " + name)


def audit(stage):
    folder, name = os.path.split(stage)
    arcpy.CreateFileGDB_management(folder, name)
    grid = os.path.join(GDB, GRID)
    damage = damage_by_cell(stage, grid)
    if damage != by_cell(SOURCE, VALUE_FIELDS):
        raise RuntimeError("Recomputed 250 m damage differs from stored results")
    if population_by_cell(grid) != by_cell(SOURCE, POPFIELDS):
        raise RuntimeError("Recomputed 250 m population differs from stored results")
    if health.route_cells(SOURCE, os.path.join(GDB, CENTERS)) != by_cell(SOURCE, health.FIELD_NAMES):
        raise RuntimeError("Recomputed 250 m health access differs from stored results")
    source, scale = norm.inputs_and_scale(SOURCE)
    normalized = norm.normalized_rows(source, scale)
    if normalized != by_cell(SOURCE, norm.FIELDS + [norm.READY]):
        raise RuntimeError("Recomputed 250 m normalized indicators differ from stored results")
    if priority.expected_results(normalized) != by_cell(SOURCE, priority.RESULT_FIELDS):
        raise RuntimeError("Recomputed 250 m scores differ from stored results")
    results, _, _ = measure(SOURCE)
    if results != by_cell(SOURCE, SENSITIVITY_FIELDS):
        raise RuntimeError("Recomputed 250 m stability differs from stored results")
    print("Re-ran and verified all six 250 m analysis phases from the project inputs")


def render(frame, layer, template, field, breaks, labels):
    arcpy.mapping.UpdateLayer(frame, layer, template, True)
    if layer.symbologyType != "GRADUATED_COLORS":
        raise RuntimeError("The layer did not receive graduated colors")
    legend = layer.symbology
    if legend.valueField != field:
        legend.valueField = field
    legend.classBreakValues = breaks
    legend.classBreakLabels = labels


def priority_breaks():
    values = by_cell(os.path.join(GDB, PRIORITY), [priority.RANK, priority.SCORE])
    scores = {rank: score for rank, score in values.values() if rank is not None}
    cutoffs = rank_cutoffs(len(scores))
    return [0.0] + [(scores[rank] + scores[rank + 1]) / 2.0
                    for rank in reversed(cutoffs[:-1])] + [1.0]


def configure_map(stage):
    os.chdir(PROJECT)
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    layers = norm.local_layers(document, frame)
    parent, = [layer for layer in layers if layer.isGroupLayer and layer.longName == PARENT]
    group_path = PARENT + "\\" + GROUP
    if any(layer.longName == group_path for layer in layers):
        raise RuntimeError("The 250 m display group already exists. Verify it before rerunning.")
    group_template, = [layer for layer in layers if layer.isGroupLayer
                       and layer.longName == PARENT + "\\NoData"]
    template_path = os.path.join(os.path.dirname(stage), "Group250_Template.lyr")
    group_template.saveACopy(template_path)
    empty = arcpy.mapping.Layer(template_path)
    empty.name = GROUP
    arcpy.mapping.AddLayerToGroup(frame, parent, empty, "TOP")
    group, = [layer for layer in arcpy.mapping.ListLayers(document, "", frame)
              if layer.longName == group_path]
    for layer in arcpy.mapping.ListLayers(document, "", frame):
        if layer.longName.startswith(group_path + "\\"):
            arcpy.mapping.RemoveLayer(frame, layer)

    damage_template, = [layer for layer in layers
                        if layer.name == "Grid_100m_Damage_2016" and layer.symbologyType == "GRADUATED_COLORS"]
    dataset_paths = {name: norm.path_key(os.path.join(GDB, name)) for name in DISPLAY_ORDER}
    for layer in layers:
        if not layer.isGroupLayer and norm.path_key(layer.dataSource) in dataset_paths.values():
            arcpy.mapping.RemoveLayer(frame, layer)

    for name in DISPLAY_ORDER:
        layer = arcpy.mapping.Layer(os.path.join(GDB, name))
        layer.visible = name == DAMAGE
        arcpy.mapping.AddLayerToGroup(frame, group, layer, "BOTTOM")
    children = [layer for layer in arcpy.mapping.ListLayers(document, "", frame)
                if layer.longName.startswith(group_path + "\\")]
    if [layer.name for layer in children] != list(DISPLAY_ORDER):
        raise RuntimeError("The 250 m layers are not in the requested group")
    current = {layer.name: layer for layer in children}
    max_damage = max(counts_for(os.path.join(GDB, DAMAGE)))
    render(frame, current[DAMAGE], damage_template, TOTAL_FIELD,
           [0, 0.5, 11, 24, 40, max_damage], DAMAGE_LABELS)
    render(frame, current[PRIORITY], damage_template, priority.SCORE,
           priority_breaks(), PRIORITY_LABELS)

    # The active view opens on the 250 m damage map so the new classification is immediately visible.
    for layer in arcpy.mapping.ListLayers(document, "", frame):
        if not layer.isGroupLayer and layer.visible and layer.longName != group_path + "\\" + DAMAGE:
            layer.visible = False
    group.visible = True
    parent.visible = True
    extent = current[DAMAGE].getExtent()
    margin = 0.05 * max(extent.XMax - extent.XMin, extent.YMax - extent.YMin)
    frame.extent = arcpy.Extent(extent.XMin - margin, extent.YMin - margin,
                                extent.XMax + margin, extent.YMax + margin)
    document.save()


def verify_map():
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    group_path = PARENT + "\\" + GROUP
    children = [layer for layer in norm.local_layers(document, frame)
                if layer.longName.startswith(group_path + "\\")]
    if [layer.name for layer in children] != list(DISPLAY_ORDER):
        raise RuntimeError("The 250 m group does not contain the complete analysis in order")
    for layer in children:
        path = os.path.join(GDB, layer.name)
        if norm.path_key(layer.dataSource) != norm.path_key(path):
            raise RuntimeError("Unexpected 250 m source: " + layer.name)
        if layer.name not in (DAMAGE, PRIORITY):
            continue
        field, labels = ((TOTAL_FIELD, DAMAGE_LABELS) if layer.name == DAMAGE
                         else (priority.SCORE, PRIORITY_LABELS))
        if (layer.symbologyType != "GRADUATED_COLORS" or layer.symbology.valueField != field
                or list(layer.symbology.classBreakLabels) != labels):
            raise RuntimeError("Incorrect saved classification: " + layer.name)
        print(layer.name + ": " + str(layer.symbology.classBreakValues))
    if [layer.name for layer in children if layer.visible] != [DAMAGE]:
        raise RuntimeError("250 m damage was not saved as the active view")
    print("Verified all eight map layers and both 250 m classifications")


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "verify_map":
        verify_map()
    else:
        {"build": build, "copy": copy_stages, "configure_map": configure_map, "audit": audit}[action](sys.argv[2])
