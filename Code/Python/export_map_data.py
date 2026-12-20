# -*- coding: utf-8 -*-
from __future__ import print_function

import json
import math
import os
import sys

import arcpy


AREA_NAMES = {
    "duma": u"دوما",
    "douma": u"دوما",
    "zumalka": u"زملكا",
    "zamalka": u"زملكا",
    "saqba": u"سقبا",
    "qaboun": u"القابون",
    "mesraba": u"مسرابا",
    "madyara": u"مديرا",
    "jobar": u"جوبر",
    "jisreen": u"جسرين",
    "irbin": u"عربين",
    "arbin": u"عربين",
}
ROADS = {"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
         "secondary", "secondary_link", "tertiary", "tertiary_link"}
CELL_FIELDS = [
    "CellID", "SHAPE@", "Dmg_Total", "Dmg_Destroyed", "Dmg_Severe", "Dmg_Moderate",
    "Pop2025_Est", "HealthDist_m", "Priority_Score", "Priority_Rank", "MC_Top20_Pct",
    "Damage_Contrib", "Population_Contrib", "HealthGap_Contrib",
]


def main(gdb, output):
    def path(name):
        return os.path.join(gdb, name)

    with arcpy.da.SearchCursor(path("Study_Area_Mask_UTM37N"), ["Area_Name", "SHAPE@"]) as rows:
        areas = list(rows)
    mask = areas[0][1]
    for _, geometry in areas[1:]:
        mask = mask.union(geometry)
    if mask.spatialReference.factoryCode != 32637:
        raise RuntimeError("Expected projected study-area geometry in UTM 37N")
    extent = mask.extent

    def xy(x, y):
        return [round(x - extent.XMin, 1), round(extent.YMax - y, 1)]

    def ring_geometry(geometry):
        return [[xy(x, y) for x, y in ring] for ring in json.loads(geometry.JSON)["rings"]]

    districts = []
    for name, geometry in areas:
        label = geometry.labelPoint
        districts.append({"name": AREA_NAMES.get(name.lower(), name),
                          "label": xy(label.X, label.Y),
                          "rings": ring_geometry(geometry)})

    road_paths = []
    with arcpy.da.SearchCursor(path("OSM_Roads_Study_ExternalBoundary"), ["fclass", "SHAPE@"]) as rows:
        for category, geometry in rows:
            if category in ROADS:
                for line in json.loads(geometry.JSON)["paths"]:
                    road_paths.append({"major": category.startswith(("trunk", "primary")),
                                       "line": [xy(x, y) for x, y in line]})

    def layer(dataset):
        fields = CELL_FIELDS + ["CoverageEligible", "CoverageRequiredPct", "CoverageStatus"]
        cells = []
        with arcpy.da.SearchCursor(path(dataset), fields) as rows:
            for row in rows:
                (cell_id, geometry, count, destroyed, severe, moderate, pop, distance, score, rank,
                 stability, damage_part, pop_part, distance_part) = row[:14]
                if geometry.area <= 0 or count != destroyed + severe + moderate:
                    raise RuntimeError("Invalid exported cell " + cell_id)
                eligible, threshold, status = row[14:]
                cells.append({
                    "id": cell_id, "rings": ring_geometry(geometry), "area": round(geometry.area, 4),
                    "damage": count, "destroyed": destroyed, "severe": severe, "moderate": moderate,
                    "population": pop, "distance": distance, "score": score, "rank": rank,
                    "stability": stability, "parts": [damage_part, pop_part, distance_part],
                    "eligible": bool(eligible), "threshold": threshold, "eligibility": status,
                })
        cells.sort(key=lambda cell: cell["id"])
        rated = sum(cell["score"] is not None for cell in cells)
        return {
            "cells": cells, "scored": rated, "topCutoff": int(math.ceil(0.20 * rated)),
            "damagedCells": sum(cell["damage"] > 0 for cell in cells),
            "damageRecords": sum(cell["damage"] for cell in cells),
            "damageWithoutScore": sum(cell["damage"] > 0 and cell["score"] is None for cell in cells),
        }

    fine = layer("Grid_100m_Recovery_Coverage")
    coarse = layer("Grid_250m_Recovery_Coverage")
    summary_fields = ["TargetPct", "ActualPct", "Selected_ha", "SelectedCells",
                      "DamageRecords", "EligibleCells", "Eligible_ha"]
    summaries = {}
    for scale, grid, table in (("100", fine, "Recovery_Coverage_Summary"),
                               ("250", coarse, "Recovery_Coverage_Summary_250m")):
        with arcpy.da.SearchCursor(path(table), summary_fields) as rows:
            summary = {str(row[0]): dict(zip(summary_fields, row)) for row in rows}
        if set(summary) != {"10", "20", "30", "100"}:
            raise RuntimeError("Missing ArcMap coverage scenarios for scale " + scale)
        eligible = [cell for cell in grid["cells"] if cell["eligible"]]
        eligible_area = sum(cell["area"] for cell in eligible) / 10000.0
        for row in summary.values():
            selected = [cell for cell in eligible if cell["threshold"] <= row["TargetPct"]]
            selected_area = sum(cell["area"] for cell in selected) / 10000.0
            if (len(selected) != row["SelectedCells"] or len(eligible) != row["EligibleCells"]
                    or sum(cell["damage"] for cell in selected) != row["DamageRecords"]
                    or abs(selected_area - row["Selected_ha"]) > 0.001
                    or abs(eligible_area - row["Eligible_ha"]) > 0.001):
                raise RuntimeError("Export disagrees with the ArcMap coverage totals for scale " + scale)
        summaries[scale] = summary
    if (len(fine["cells"]), len(coarse["cells"])) != (3655, 572):
        raise RuntimeError("Grid sizes differ from the checked ArcMap results")
    data = {
        "extent": [0, 0, round(extent.width, 1), round(extent.height, 1)],
        "mask": ring_geometry(mask),
        "districts": districts, "roads": road_paths,
        "grids": {"100": fine, "250": coarse}, "coverage": summaries,
    }
    with open(output, "wb") as destination:
        destination.write("window.JOBAR_DATA = ")
        destination.write(json.dumps(data, ensure_ascii=True, separators=(",", ":")))
        destination.write(";\n")
    print("Verified %d + %d grid cells, %d named areas, %d road paths, and %d coverage scenarios"
          % (len(fine["cells"]), len(coarse["cells"]), len(districts), len(road_paths),
             sum(len(summary) for summary in summaries.values())))


if __name__ == "__main__":
    main(*sys.argv[1:])
