"use strict";

window.createJobarBasemap = (ctx, data) => {
  const background = "#f5f2eb";
  const landColors = {crops: "#e8ebd7", urban: "#eae5dc", green: "#dbe8d0", water: "#adcedb"};
  const roadStyles = {
    lane: {width: 0.52, casing: "#d8d1c6", surface: "#fffdf9", minScale: 0.085},
    street: {width: 0.82, casing: "#d3ccbf", surface: "#fffdf9", minScale: 0},
    collector: {width: 1.45, casing: "#cfc4ae", surface: "#fff4d6", minScale: 0},
    highway: {width: 2.1, casing: "#c6af84", surface: "#fbe4ad", minScale: 0},
  };
  function path(lines, closed = false) {
    const target = new Path2D();
    for (const line of lines || []) {
      if (!line.length) continue;
      target.moveTo(...line[0]);
      for (let index = 1; index < line.length; index += 1) {
        target.lineTo(...line[index]);
      }
      if (closed) target.closePath();
    }
    return target;
  }

  function paintProjected(project, paint) {
    const [x, y] = project(0, 0);
    const [eastX, eastY] = project(1, 0);
    const [southX, southY] = project(0, 1);
    const a = eastX - x, b = eastY - y, c = southX - x, d = southY - y;
    ctx.save();
    ctx.transform(a, b, c, d, x, y);
    paint(Math.sqrt(Math.abs(a * d - b * c)));
    ctx.restore();
  }

  const land = Object.entries(landColors).map(([group, color]) => ({color, path: path(data.polygons[group], true)}));
  const water = path(data.lines.water);
  const roads = Object.entries(roadStyles).map(([group, style]) => ({group, ...style, path: path(data.lines[group])}));
  const reliefRoads = roads.filter(({group}) => group === "collector" || group === "highway");
  const buildingTiles = data.buildings.map((tile) => ({...tile, path: null}));

  function fadeEdges() {
    const [west, north, east, south] = data.bounds;
    const inset = 1100;
    const sides = [
      [[west, 0, west + inset, 0], [west, north, inset, south - north]],
      [[east, 0, east - inset, 0], [east - inset, north, inset, south - north]],
      [[0, north, 0, north + inset], [west, north, east - west, inset]],
      [[0, south, 0, south - inset], [west, south - inset, east - west, inset]],
    ];
    for (const [stops, rectangle] of sides) {
      const gradient = ctx.createLinearGradient(...stops);
      gradient.addColorStop(0, background);
      gradient.addColorStop(1, background + "00");
      ctx.fillStyle = gradient;
      ctx.fillRect(...rectangle);
    }
  }

  return {
    background,
    labels: data.labels.map(({name, point}) => ({name, label: point})),
    drawGround(visible, scale) {
      for (const feature of land) {
        ctx.fillStyle = feature.color;
        ctx.fill(feature.path);
      }
      ctx.strokeStyle = "#a8c9d7";
      ctx.lineWidth = 1.1 / scale;
      ctx.stroke(water);
      if (scale < 0.11) return;
      ctx.fillStyle = "#cec2b3";
      for (const tile of buildingTiles) {
        const [left, top, right, bottom] = tile.box;
        if (right < visible[0] || bottom < visible[1] || left > visible[2] || top > visible[3]) continue;
        if (!tile.path) tile.path = path(tile.rings, true);
        ctx.fill(tile.path);
      }
    },
    drawStreets(scale, overAnalysis) {
      ctx.save();
      ctx.lineJoin = ctx.lineCap = "round";
      ctx.globalAlpha = overAnalysis ? 0.78 : 1;
      for (const road of roads) {
        if (scale < road.minScale) continue;
        const width = road.width * Math.min(1.65, Math.max(1, Math.sqrt(scale / 0.075)));
        ctx.lineWidth = (width + 0.72) / scale;
        ctx.strokeStyle = road.casing;
        ctx.stroke(road.path);
        ctx.lineWidth = width / scale;
        ctx.strokeStyle = road.surface;
        ctx.stroke(road.path);
      }
      ctx.restore();
    },
    fadeEdges,
    drawReliefGround(project) {
      paintProjected(project, (scale) => {
        for (const feature of land) {
          ctx.fillStyle = feature.color;
          ctx.fill(feature.path);
        }
        ctx.lineWidth = 1 / scale;
        ctx.strokeStyle = "#a8c9d7";
        ctx.stroke(water);
      });
    },
    drawReliefStreets(project) {
      paintProjected(project, (scale) => {
        for (const road of reliefRoads) {
          ctx.lineWidth = road.width / scale;
          ctx.strokeStyle = road.casing;
          ctx.stroke(road.path);
          ctx.lineWidth = road.width * 0.6 / scale;
          ctx.strokeStyle = road.surface;
          ctx.stroke(road.path);
        }
      });
    },
    fadeReliefEdges(project) {
      paintProjected(project, fadeEdges);
    },
  };
};
