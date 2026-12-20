from __future__ import print_function

import heapq
import json
import math
import os
import sys
from collections import Counter, defaultdict, namedtuple

import arcpy
import numpy

from build_damage_indicator import GDB, MAP, PROJECT
from build_population_indicator import grid_records


GRID = os.path.join(GDB, "Grid_100m_Damage_Pop2025")
CENTERS = os.path.join(GDB, "Grid_100m_Centers")
ROADS = os.path.join(GDB, "OSM_Roads_Study_ExternalBoundary")
OUTPUT = "Grid_100m_DmgPop_HealthAccess"
MAX_CONNECTOR_M = 250.0
ROAD_TYPES = {
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
    "residential", "living_street", "service",
}
HEALTH_TYPES = {"hospital", "clinic"}
FIELDS = (
    ("HealthDist_m", "DOUBLE", None, "Estimated access distance to nearest mapped health facility (m)"),
    ("HealthRoad_m", "DOUBLE", None, "Length along roads (m)"),
    ("HealthOrigSnap_m", "DOUBLE", None, "Cell center to nearest road connector (m)"),
    ("HealthDestSnap_m", "DOUBLE", None, "Road to mapped facility connector (m)"),
    ("HealthOSM_ID", "TEXT", 40, "Nearest mapped facility OSM type and ID"),
    ("HealthType", "TEXT", 16, "Nearest mapped facility category"),
    ("HealthName", "TEXT", 254, "Nearest mapped facility name"),
    ("HealthStatus", "TEXT", 24, "Health access routing status"),
)
FIELD_NAMES = [field[0] for field in FIELDS]
Edge = namedtuple("Edge", "start end a b length direction snap_allowed")
Facility = namedtuple("Facility", "key kind name xy")
Snap = namedtuple("Snap", "edge along distance")


def load_roads():
    node_ids = {}
    endpoints = defaultdict(set)
    edges = []
    class_counts = Counter()
    fields = ["fclass", "oneway", "layer", "bridge", "tunnel", "SHAPE@"]
    with arcpy.da.SearchCursor(ROADS, fields) as rows:
        for kind, direction, level, bridge, tunnel, geometry in rows:
            if kind not in ROAD_TYPES:
                continue
            if direction not in ("F", "T", "B"):
                raise RuntimeError("Unrecognized road direction: %r" % direction)
            if not geometry or not geometry.pointCount:
                raise RuntimeError("A qualifying road has no geometry")
            class_counts[kind] += 1
            level = int(level or 0)
            snap_allowed = level == 0 and bridge != "T" and tunnel != "T"
            for part in geometry:
                xy = [(point.X, point.Y) for point in part]
                vertices = []
                for x, y in xy:
                    key = (int(round(x * 1000)), int(round(y * 1000)))
                    vertex = node_ids.setdefault(key + (level,), len(node_ids))
                    vertices.append((key, vertex))
                if len(vertices) < 2:
                    continue
                for key, vertex in (vertices[0], vertices[-1]):
                    endpoints[key].add(vertex)
                for i in range(len(xy) - 1):
                    a, b = xy[i:i + 2]
                    start, end = vertices[i][1], vertices[i + 1][1]
                    length = distance(a, b)
                    if start != end and length > 0.0:
                        edges.append(Edge(start, end, a, b, length, direction, snap_allowed))
    if not edges:
        raise RuntimeError("The study roads contain no eligible network segments")
    return edges, endpoints, len(node_ids), class_counts


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def load_facilities():
    fields = ["osm_id", "fclass", "name", "SHAPE@"]
    points = []
    facilities = {}
    duplicate_areas = 0
    with arcpy.da.SearchCursor(os.path.join(GDB, "OSM_Service_Points_UTM37N"), fields) as rows:
        for osm_id, kind, name, geom in rows:
            if kind in HEALTH_TYPES:
                p = geom.firstPoint
                facility = Facility("node:%s" % osm_id, kind, name, (p.X, p.Y))
                points.append((facility, geom))
                facilities[facility.key] = facility
    with arcpy.da.SearchCursor(os.path.join(GDB, "OSM_Service_Areas_UTM37N"), fields) as rows:
        for osm_id, kind, name, geom in rows:
            if kind not in HEALTH_TYPES:
                continue
            p = geom.labelPoint
            xy = (p.X, p.Y)
            normalized = (name or "").strip().lower()
            same_site = any(
                point.kind == kind and (
                    not geom.disjoint(point_geom)
                    or (normalized and normalized == (point.name or "").strip().lower()
                        and distance(xy, point.xy) <= 50.0))
                for point, point_geom in points
            )
            if same_site:
                duplicate_areas += 1
                continue
            facility = Facility("area:%s" % osm_id, kind, name, xy)
            facilities[facility.key] = facility
    if not facilities:
        raise RuntimeError("No mapped hospitals or clinics were found in the service layers")
    return facilities, duplicate_areas


def snap_to_roads(edges, locations):
    eligible = [i for i, edge in enumerate(edges) if edge.snap_allowed]
    if not eligible:
        raise RuntimeError("No surface road segments are available for location")
    a = numpy.array([edges[i].a for i in eligible])
    delta = numpy.array([edges[i].b for i in eligible]) - a
    length2 = (delta * delta).sum(axis=1)
    snaps = {}
    for key, xy in locations.items():
        displacement = xy - a
        t = numpy.clip((displacement * delta).sum(axis=1) / length2, 0.0, 1.0)
        residual = displacement - t[:, None] * delta
        distance2 = (residual * residual).sum(axis=1)
        index = numpy.argmin(distance2)
        edge_index = eligible[index]
        snaps[key] = Snap(edge_index, float(t[index] * edges[edge_index].length),
                          math.sqrt(float(distance2[index])))
    return snaps


def graph_with_snaps(edges, endpoints, base_node_count, located):
    snapped_edges = defaultdict(list)
    for key, snap in located.items():
        snapped_edges[snap.edge].append((snap.along, key))
    forward = [[] for _ in range(base_node_count)]
    reverse = [[] for _ in range(base_node_count)]
    nodes = {}

    def add_arc(a, b, weight):
        forward[a].append((b, weight))
        reverse[b].append((a, weight))

    # Coincident endpoints connect grade transitions without connecting flyover crossings.
    for group in endpoints.values():
        if len(group) > 1:
            junction = min(group)
            for member in group.difference([junction]):
                add_arc(junction, member, 0.0)
                add_arc(member, junction, 0.0)

    for index, edge in enumerate(edges):
        stops = [(0.0, edge.start)]
        for along, key in sorted(snapped_edges.get(index, [])):
            if along <= 1e-7:
                node = edge.start
            elif edge.length - along <= 1e-7:
                node = edge.end
            elif abs(along - stops[-1][0]) <= 1e-7:
                node = stops[-1][1]
            else:
                node = len(forward)
                forward.append([])
                reverse.append([])
                stops.append((along, node))
            nodes[key] = node
        stops.append((edge.length, edge.end))
        for (a_length, a), (b_length, b) in zip(stops, stops[1:]):
            weight = b_length - a_length
            if edge.direction != "T":
                add_arc(a, b, weight)
            if edge.direction != "F":
                add_arc(b, a, weight)
    return forward, reverse, nodes


def shortest_from_facilities(reverse, destinations):
    nearest = {}
    queue = []
    for node, distance_to_facility, facility_id in destinations:
        label = (distance_to_facility, facility_id)
        if node not in nearest or label < nearest[node]:
            nearest[node] = label
            heapq.heappush(queue, label + (node,))
    while queue:
        length, facility_id, node = heapq.heappop(queue)
        if nearest[node] != (length, facility_id):
            continue
        for next_node, cost in reverse[node]:
            label = (length + cost, facility_id)
            if next_node not in nearest or label < nearest[next_node]:
                nearest[next_node] = label
                heapq.heappush(queue, label + (next_node,))
    return nearest


def verify_forward_route(start, forward, facilities_by_node):
    queue = [(0.0, start)]
    distances = {start: 0.0}
    best = float("inf")
    while queue:
        length, node = heapq.heappop(queue)
        if length > best:
            break
        if distances[node] != length:
            continue
        for offset in facilities_by_node.get(node, ()):
            best = min(best, length + offset)
        for next_node, cost in forward[node]:
            step = length + cost
            if step < distances.get(next_node, float("inf")):
                distances[next_node] = step
                heapq.heappush(queue, (step, next_node))
    return best


def route_cells(grid=GRID, centers_path=CENTERS):
    for name in (grid, centers_path, ROADS, os.path.join(GDB, "OSM_Service_Points_UTM37N"),
                 os.path.join(GDB, "OSM_Service_Areas_UTM37N")):
        if arcpy.Describe(name).spatialReference.factoryCode != 32637:
            raise RuntimeError("Expected UTM zone 37N for " + name)
    centers = {}
    with arcpy.da.SearchCursor(centers_path, ["CellID", "SHAPE@XY"]) as rows:
        for cell_id, xy in rows:
            if cell_id in centers:
                raise RuntimeError("Duplicate cell center ID: " + cell_id)
            centers[cell_id] = xy
    if set(centers) != set(grid_records(grid, includes_population=True)):
        raise RuntimeError("The center points and indicator polygons disagree")

    edges, endpoints, node_count, road_classes = load_roads()
    facilities, duplicates = load_facilities()
    locations = dict(centers)
    locations.update({key: fac.xy for key, fac in facilities.items()})
    snaps = snap_to_roads(edges, locations)
    located = {key: snap for key, snap in snaps.items() if snap.distance <= MAX_CONNECTOR_M}
    forward, reverse, nodes = graph_with_snaps(edges, endpoints, node_count, located)
    destinations = [(nodes[key], located[key].distance, key) for key in facilities if key in located]
    if not destinations:
        raise RuntimeError("No hospital or clinic could be located on the road network")
    nearest = shortest_from_facilities(reverse, destinations)
    records = {}
    for key in centers:
        origin_snap = snaps[key].distance
        if key not in located:
            records[key] = (None, None, origin_snap, None, None, None, None, "Beyond 250 m")
        elif nodes[key] not in nearest:
            records[key] = (None, None, origin_snap, None, None, None, None, "No connected route")
        else:
            length, facility_id = nearest[nodes[key]]
            facility = facilities[facility_id]
            dest_snap = snaps[facility_id].distance
            total = origin_snap + length
            road = max(0.0, length - dest_snap)
            if total + 0.01 < distance(centers[key], facility.xy):
                raise RuntimeError("A route is shorter than straight-line distance: " + key)
            records[key] = (total, road, origin_snap, dest_snap, facility.key, facility.kind, facility.name, "Routed")

    routed = sorted(key for key in centers if records[key][-1] == "Routed")
    disconnected = sorted(key for key in centers if records[key][-1] == "No connected route")
    if not routed:
        raise RuntimeError("No cells could reach a mapped facility")
    undirected_reachable = set(node for node, _, _ in destinations)
    pending = list(undirected_reachable)
    while pending:
        node = pending.pop()
        for other, _ in forward[node] + reverse[node]:
            if other not in undirected_reachable:
                undirected_reachable.add(other)
                pending.append(other)
    facility_by_node = defaultdict(list)
    for node, offset, _ in destinations:
        facility_by_node[node].append(offset)
    probes = set([routed[0], routed[len(routed) // 2], routed[-1],
                  max(routed, key=lambda k: records[k][0])] + disconnected[:2])
    for key in probes:
        length = verify_forward_route(nodes[key], forward, facility_by_node)
        if key in disconnected:
            if not math.isinf(length):
                raise RuntimeError("Independent route check found a missing route")
        elif abs(length + snaps[key].distance - records[key][0]) > 0.0001:
            raise RuntimeError("Independent forward route check disagrees at " + key)

    summary = {
        "cells": len(records),
        "status_counts": Counter(row[-1] for row in records.values()),
        "facility_counts": Counter(fac.kind for fac in facilities.values()),
        "duplicate_areas_removed": duplicates,
        "located_facilities": len(destinations),
        "used_facilities": len(set(records[key][4] for key in routed)),
        "road_features_used": sum(road_classes.values()),
        "no_route_if_ignoring_directions": sum(nodes[key] not in undirected_reachable for key in disconnected),
        "path_length_min_m": min(records[key][0] for key in routed),
        "path_length_max_m": max(records[key][0] for key in routed),
        "path_length_median_m": float(numpy.median([records[key][0] for key in routed])),
        "independent_route_checks": len(probes),
    }
    print(json.dumps(summary, sort_keys=True))
    return records


def validate(path):
    if grid_records(path, includes_population=True) != grid_records(GRID, includes_population=True):
        raise RuntimeError("The first two indicators or grid geometry changed")
    records = {}
    with arcpy.da.SearchCursor(path, ["CellID"] + FIELD_NAMES) as rows:
        for row in rows:
            cell_id, total, road, origin_snap, dest_snap, facility, kind, _, status = row
            if status == "Routed":
                if (None in (total, road, origin_snap, dest_snap, facility)
                        or kind not in HEALTH_TYPES or road < 0.0
                        or not (0.0 <= origin_snap <= MAX_CONNECTOR_M)
                        or not (0.0 <= dest_snap <= MAX_CONNECTOR_M)
                        or abs(total - road - origin_snap - dest_snap) > 0.0001):
                    raise RuntimeError("Invalid route result at " + cell_id)
            elif (status not in ("Beyond 250 m", "No connected route")
                    or any(value is not None for value in (total, road, dest_snap, facility, kind))
                    or origin_snap is None
                    or (status == "Beyond 250 m") != (origin_snap > MAX_CONNECTOR_M)):
                raise RuntimeError("Invalid missing-route result at " + cell_id)
            records[cell_id] = row[1:]
    return records


def build(stage):
    results = route_cells()
    folder, name = os.path.split(stage)
    arcpy.CreateFileGDB_management(folder, name)
    output = os.path.join(stage, OUTPUT)
    arcpy.Copy_management(GRID, output)
    for name, field_type, length, alias in FIELDS:
        options = {"field_alias": alias}
        if length:
            options["field_length"] = length
        arcpy.AddField_management(output, name, field_type, **options)
    with arcpy.da.UpdateCursor(output, ["CellID"] + FIELD_NAMES) as rows:
        for row in rows:
            rows.updateRow((row[0],) + results[row[0]])
    if validate(output) != results:
        raise RuntimeError("Saved routes differ from computed routes")
    print("Verified staged output: " + output)


def publish(stage):
    staged = os.path.join(stage, OUTPUT)
    target = os.path.join(GDB, OUTPUT)
    expected = validate(staged)
    if not arcpy.Exists(target):
        arcpy.Copy_management(staged, target)
    if validate(target) != expected:
        raise RuntimeError("Project output differs from the validated access indicator")
    print("Verified project output: " + target)


def verify_map(stage):
    os.chdir(PROJECT)
    target = os.path.join(GDB, OUTPUT)
    if validate(target) != validate(os.path.join(stage, OUTPUT)):
        raise RuntimeError("Project output differs from the verified health access indicator")
    document = arcpy.mapping.MapDocument(MAP)
    expected = os.path.normcase(os.path.normpath(target))
    match = [layer for layer in arcpy.mapping.ListLayers(document)
             if layer.supports("DATASOURCE") and not layer.isBroken
             and os.path.normcase(os.path.normpath(layer.dataSource)) == expected]
    if len(match) != 1 or not match[0].longName.startswith("02_Study_Area_Clipped_Data\\"):
        raise RuntimeError("Expected one health access layer in the study-area group")
    print("Verified in map: " + match[0].longName)


if __name__ == "__main__":
    action, stage = sys.argv[1:]
    if action == "audit":
        route_cells()
    else:
        {"build": build, "publish": publish, "verify_map": verify_map}[action](stage)
