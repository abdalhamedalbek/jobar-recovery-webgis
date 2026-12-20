"use strict";

window.createJobarRelief = (ctx, data, containsPoint, basemap) => {
  const baseYaw = -0.58, basePitch = 0.64;
  const maxColumn = 3550;
  const maxDamage = Object.values(data.grids).reduce((max, grid) =>
    grid.cells.reduce((value, cell) => Math.max(value, cell.damage), max), 1);
  const boundary = "#617c72";
  const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
  const shadeCache = new Map();
  let yaw = baseYaw, pitch = basePitch, box = data.extent;
  let width = 1, height = 1, scale = 1, zoomLevel = 1, panX = 0, panY = 0;
  let originX = 0, originY = 0, focusX = 0, focusY = 0;
  let cos = 1, sin = 0, groundY = 1, rise = 1;
  let hits = [];

  function shade(color, factor) {
    const key = color + factor;
    if (!shadeCache.has(key)) {
      const rgb = [1, 3, 5].map((index) => Math.round(parseInt(color.slice(index, index + 2), 16) * factor));
      shadeCache.set(key, "rgb(" + rgb.join(",") + ")");
    }
    return shadeCache.get(key);
  }

  function projectedGround(x, y) {
    const dx = x - focusX, dy = y - focusY;
    return [dx * cos + dy * sin, -dx * sin + dy * cos];
  }

  function project(x, y, z = 0) {
    const [a, b] = projectedGround(x, y);
    return [originX + a * scale, originY + (b * groundY - z * rise) * scale];
  }

  function updateCamera() {
    cos = Math.cos(yaw); sin = Math.sin(yaw);
    groundY = Math.sin(pitch); rise = Math.cos(pitch);
    focusX = (box[0] + box[2]) / 2;
    focusY = (box[1] + box[3]) / 2;
    const outlines = box === data.extent ? data.mask.flat() :
      [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]];
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
    for (const [x, y] of outlines) {
      const [a, b] = projectedGround(x, y);
      left = Math.min(left, a); right = Math.max(right, a);
      top = Math.min(top, b * groundY); bottom = Math.max(bottom, b * groundY);
    }
    const headroom = maxColumn * rise * 0.75;
    const padding = width < 520 ? 0.84 : 0.87;
    const homeScale = padding * Math.min(width / Math.max(1, right - left),
      height / Math.max(1, bottom - top + headroom));
    scale = homeScale * zoomLevel;
    // Center the full scene at its initial zoom while keeping the orbit centered on the ground.
    originX = (width - (right + left) * homeScale) / 2 + panX;
    originY = (height - (bottom + top - headroom) * homeScale) / 2 + panY;
  }

  function path(rings, z, closed = true) {
    ctx.beginPath();
    for (const ring of rings) {
      if (!ring.length) continue;
      ctx.moveTo(...project(...ring[0], z));
      for (let i = 1; i < ring.length; i += 1) ctx.lineTo(...project(...ring[i], z));
      if (closed) ctx.closePath();
    }
  }

  function screenPath(rings) {
    ctx.beginPath();
    for (const ring of rings) {
      ctx.moveTo(...ring[0]);
      for (let i = 1; i < ring.length; i += 1) ctx.lineTo(...ring[i]);
      ctx.closePath();
    }
  }

  function floor() {
    ctx.fillStyle = basemap.background;
    ctx.fillRect(0, 0, width, height);
    basemap.drawReliefGround(project);
    path(data.mask, 0);
    ctx.fillStyle = "#d5e7d755";
    ctx.fill("evenodd");
    ctx.strokeStyle = boundary;
    ctx.lineWidth = 1.05;
    ctx.stroke();
  }

  function columnHeight(cell, state, outline) {
    if (state.mode === "damage") return maxColumn * Math.sqrt(cell.damage / maxDamage);
    if (state.mode === "coverage" && !outline) return 0;
    return cell.score === null ? 0 : maxColumn * cell.score;
  }

  function drawTile(tile, selected, hovered) {
    const {cell, z, color, outline} = tile;
    const corners = cell.rings.map((ring) => ring.map(([x, y]) => project(x, y, z)));
    const sides = [];
    if (z > 0) {
      for (let k = 0; k < cell.rings.length; k += 1) {
        const ring = cell.rings[k];
        for (let i = 0; i < ring.length; i += 1) {
          const j = (i + 1) % ring.length;
          const a = ring[i], b = ring[j];
          const dx = b[0] - a[0], dy = b[1] - a[1];
          // Exterior and hole rings have opposite winding in the exported ArcGIS geometry.
          const facing = -dy * sin - dx * cos;
          if (facing <= 0.01) continue;
          const face = [corners[k][i], corners[k][j], project(...b), project(...a)];
          screenPath([face]);
          const light = (dy + dx) / Math.hypot(dx, dy);
          ctx.fillStyle = shade(color, light > 0 ? 0.64 : 0.81);
          ctx.fill();
          sides.push(face);
        }
      }
    }
    screenPath(corners);
    ctx.fillStyle = color;
    ctx.fill("evenodd");
    if (outline) {
      ctx.strokeStyle = "#ffffffe5";
      ctx.lineWidth = 1.8;
      ctx.stroke();
      ctx.strokeStyle = outline;
      ctx.lineWidth = 1.04;
      ctx.stroke();
    }
    if (selected || hovered || scale > 0.09) {
      ctx.strokeStyle = selected ? "#121a1b" : hovered ? "#fcfff6" : "#2f514125";
      ctx.lineWidth = selected ? 2 : hovered ? 1.55 : 0.44;
      ctx.stroke();
    }
    hits.push({cell, corners, sides});
  }

  function drawLabels() {
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = "700 " + (width < 520 ? 11 : 12) + 'px "Segoe UI", Arial, sans-serif';
    const placed = [];
    for (const district of [...data.districts, ...basemap.labels]) {
      const [x, y] = project(...district.label);
      if (x < 20 || x > width - 20 || y < 16 || y > height - 12) continue;
      const half = ctx.measureText(district.name).width / 2 + 8;
      const positions = [[0, -13], [0, 13], [0, -33], [26, 13], [-26, 13], [0, 30]];
      for (const [dx, dy] of positions) {
        const labelX = clamp(x + dx, half + 6, width - half - 6), labelY = y + dy;
        if (labelY < 14 || labelY > height - 10 ||
            (labelX + half > width - 172 && labelY > height - 132) ||
            placed.some(([a, b, w]) => Math.abs(a - labelX) < half + w && Math.abs(b - labelY) < 18)) continue;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(labelX, labelY);
        ctx.strokeStyle = "#3b645d92";
        ctx.lineWidth = 0.85;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(x, y, 1.9, 0, Math.PI * 2);
        ctx.fillStyle = "#254943";
        ctx.fill();
        ctx.beginPath();
        ctx.roundRect(labelX - half, labelY - 8, half * 2, 16, 4);
        ctx.fillStyle = "#fdfdf5ef";
        ctx.fill();
        ctx.fillStyle = "#214743";
        ctx.fillText(district.name, labelX, labelY);
        placed.push([labelX, labelY, half]);
        break;
      }
    }
  }

  return {
    get northAngle() { return Math.atan2(-sin, cos * groundY); },
    resize(w, h) { width = w; height = h; },
    fit(target = data.extent, reset = false) {
      box = target;
      zoomLevel = 1; panX = 0; panY = 0;
      if (reset) { yaw = baseYaw; pitch = basePitch; }
    },
    rotate(horizontal, vertical = 0) {
      yaw = (yaw + horizontal) % (Math.PI * 2);
      pitch = clamp(pitch + vertical, 0.34, 1.31);
    },
    pan(x, y) {
      panX = clamp(panX + x, -width * zoomLevel, width * zoomLevel);
      panY = clamp(panY + y, -height * zoomLevel, height * zoomLevel);
    },
    zoom(factor, x = width / 2, y = height / 2) {
      updateCamera();
      const next = clamp(zoomLevel * factor, 0.64, 9) / zoomLevel;
      zoomLevel *= next;
      panX = x - (x - originX) * next + (panX - originX);
      panY = y - (y - originY) * next + (panY - originY);
    },
    draw(grid, state, colorFor, outlineFor) {
      updateCamera();
      hits = [];
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      floor();
      const flat = [], raised = [];
      for (const cell of grid.features) {
        const color = colorFor(cell);
        const outline = outlineFor(cell);
        const x = (cell.box[0] + cell.box[2]) / 2, y = (cell.box[1] + cell.box[3]) / 2;
        const z = columnHeight(cell, state, outline);
        const [px, py] = project(x, y);
        const margin = scale * Math.hypot(cell.box[2] - cell.box[0], cell.box[3] - cell.box[1]);
        if (px + margin < 0 || px - margin > width || py + margin < 0 || py - margin - z * rise * scale > height) continue;
        const tile = {cell, z, color, outline, depth: -x * sin + y * cos};
        (z > 0 ? raised : flat).push(tile);
      }
      const paint = (tile) => drawTile(tile, tile.cell.id === state.selected, tile.cell.id === state.hovered);
      flat.forEach(paint);
      for (const district of data.districts) {
        path(district.rings, 0);
        ctx.lineWidth = 0.8;
        ctx.strokeStyle = "#607d725c";
        ctx.stroke();
      }
      if (state.roads) basemap.drawReliefStreets(project);
      basemap.fadeReliefEdges(project);
      raised.sort((a, b) => a.depth - b.depth).forEach(paint);
      drawLabels();
    },
    find(x, y) {
      for (let i = hits.length - 1; i >= 0; i -= 1) {
        const {cell, corners, sides} = hits[i];
        if (containsPoint(corners, x, y) || sides.some((side) => containsPoint([side], x, y))) return cell;
      }
      return null;
    },
  };
};
