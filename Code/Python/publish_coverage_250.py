from __future__ import print_function

import os
import shutil
import sys

import arcpy

from build_recovery_coverage import (
    CONTEXT, EXAMPLES, EXAMPLES_250, GDB, GRID, GRID_250, GROUP, MAP, PARENT,
    PROJECT, SCORE, SUMMARY, SUMMARY_250, TARGETS, local_layers, path_key,
    render, scenario_name, scenario_query, stored_rows, verify_grid_copy,
    verify_selection,
)


GROUP_PATH = PARENT + "\\" + GROUP
SCALES = (("100m_Coverage_Scenarios", GRID), ("250m_Coverage_Scenarios", GRID_250))
CONTEXT_PATH = GROUP_PATH + "\\" + CONTEXT


def find_layer(layers, path):
    layer, = (layer for layer in layers if layer.longName == path)
    return layer


def group_children(layers, path):
    return [layer for layer in layers if layer.longName.rsplit("\\", 1)[0] == path]


def verify(document, frame):
    layers = local_layers(document, frame)
    group = find_layer(layers, GROUP_PATH)
    if not group.isGroupLayer or [layer.name for layer in group_children(layers, GROUP_PATH)] != [
            SCALES[0][0], SCALES[1][0], CONTEXT]:
        raise RuntimeError("The coverage group should contain the two scales above the study-area context")
    context = find_layer(layers, CONTEXT_PATH)
    if (not context.visible or context.transparency != 90 or
            path_key(context.dataSource) != path_key(os.path.join(GDB, "Study_Area_Mask_UTM37N"))):
        raise RuntimeError("The study-area context was not preserved")
    for label, grid in SCALES:
        scale_path = GROUP_PATH + "\\" + label
        if not find_layer(layers, scale_path).isGroupLayer:
            raise RuntimeError("Missing group for " + label)
        views = group_children(layers, scale_path)
        if [layer.name for layer in views] != [scenario_name(target) for target in TARGETS]:
            raise RuntimeError("Missing scenarios for " + label)
        for target, layer in zip(TARGETS, views):
            if (path_key(layer.dataSource) != path_key(os.path.join(GDB, grid)) or
                    layer.definitionQuery != scenario_query(target) or
                    layer.symbologyType != "GRADUATED_COLORS" or layer.symbology.valueField != SCORE):
                raise RuntimeError("Incorrect %s scenario for %s" % (target, label))
    tables = {path_key(table.dataSource) for table in arcpy.mapping.ListTableViews(document, "", frame)}
    expected_tables = {path_key(os.path.join(GDB, name))
                       for name in (SUMMARY, EXAMPLES, SUMMARY_250, EXAMPLES_250)}
    if not expected_tables.issubset(tables):
        raise RuntimeError("Missing a coverage summary or examples table")


def prepare_groups(document, frame, template):
    layers = local_layers(document, frame)
    coverage = find_layer(layers, GROUP_PATH)
    source_group = find_layer(layers, PARENT + "\\NoData")
    source_group.saveACopy(template)
    for label, _ in reversed(SCALES):
        empty = arcpy.mapping.Layer(template)
        empty.name = label
        empty.visible = label == SCALES[0][0]
        arcpy.mapping.AddLayerToGroup(frame, coverage, empty, "TOP")
        group_path = GROUP_PATH + "\\" + label
        children = group_children(arcpy.mapping.ListLayers(document, "", frame), group_path)
        for child in children:
            arcpy.mapping.RemoveLayer(frame, child)


def configure_map(stage):
    os.chdir(PROJECT)
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    layers = local_layers(document, frame)
    if any(layer.longName == GROUP_PATH + "\\" + SCALES[1][0] for layer in layers):
        verify(document, frame)
        return
    originals = [find_layer(layers, GROUP_PATH + "\\" + scenario_name(target)) for target in TARGETS]
    style, = (layer for layer in layers if layer.name == "Grid_250m_Recovery_Priority")
    scratch = os.path.dirname(stage)
    backup = os.path.join(scratch, "Recovery_Analysis_Working_before_coverage_250m.mxd")
    if not os.path.isfile(backup):
        shutil.copy2(MAP, backup)
    prepare_groups(document, frame, os.path.join(scratch, "Coverage_Scale_Group_Template.lyr"))
    layers = arcpy.mapping.ListLayers(document, "", frame)
    fine_group = find_layer(layers, GROUP_PATH + "\\" + SCALES[0][0])
    coarse_group = find_layer(layers, GROUP_PATH + "\\" + SCALES[1][0])
    fine_group.visible = True
    coarse_group.visible = False
    for target, original in zip(TARGETS, originals):
        template = os.path.join(scratch, "Coverage_100m_%d_Template.lyr" % target)
        original.saveACopy(template)
        layer = arcpy.mapping.Layer(template)
        arcpy.mapping.AddLayerToGroup(frame, fine_group, layer, "BOTTOM")
        arcpy.mapping.RemoveLayer(frame, original)
        coarse = arcpy.mapping.Layer(os.path.join(GDB, GRID_250))
        coarse.name = scenario_name(target)
        coarse.visible = target == TARGETS[0]
        arcpy.mapping.AddLayerToGroup(frame, coarse_group, coarse, "BOTTOM")
    bounds = [0.0, 0.2, 0.4, 0.6, 0.7, 1.0]
    labels = ["0 - 0.20", ">0.20 - 0.40", ">0.40 - 0.60", ">0.60 - 0.70", ">0.70 - 1.00"]
    layers = arcpy.mapping.ListLayers(document, "", frame)
    for target in TARGETS:
        layer = find_layer(layers, coarse_group.longName + "\\" + scenario_name(target))
        render(frame, layer, style, SCORE, bounds, labels)
        layer.definitionQuery = scenario_query(target)
    for table in (SUMMARY_250, EXAMPLES_250):
        arcpy.mapping.AddTableView(frame, arcpy.mapping.TableView(os.path.join(GDB, table)))
    verify(document, frame)
    document.save()


def publish(stage):
    for name in (GRID_250, SUMMARY_250, EXAMPLES_250):
        source = os.path.join(stage, name)
        target = os.path.join(GDB, name)
        if not arcpy.Exists(target):
            arcpy.Copy_management(source, target)
        if name == GRID_250:
            verify_grid_copy(source, target)
        elif stored_rows(source) != stored_rows(target):
            raise RuntimeError("Copied table differs from verified dataset: " + name)
    verify_selection()
    verify_selection(GRID_250, SUMMARY_250)
    configure_map(stage)


if __name__ == "__main__":
    if sys.argv[1] == "verify":
        document = arcpy.mapping.MapDocument(MAP)
        frame, = arcpy.mapping.ListDataFrames(document)
        verify(document, frame)
        print("Verified all eight saved scenario views and four supporting tables")
    else:
        publish(os.path.abspath(sys.argv[1]))
        print("Saved both coverage scales in ArcMap")
