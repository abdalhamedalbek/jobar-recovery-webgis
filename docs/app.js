"use strict";

(() => {
  const data = window.JOBAR_DATA;
  const walkthrough = window.JOBAR_WALKTHROUGH;
  const basemapData = window.JOBAR_BASEMAP;
  const get = (id) => document.getElementById(id);
  if (!data || !walkthrough || !basemapData) {
    get("map-error").hidden = false;
    return;
  }

  const modes = {
    basemap: {
      title: "Local basemap",
      intro: "Use the Map layers controls to show any combination of study boundaries, damage, population, data quality, and health access.",
    },
    study: {
      title: "Study area",
      intro: "The green outlines show the nine study areas around Jobar and Eastern Ghouta. Zoom in to see mapped streets and building footprints.",
    },
    preparation: {
      title: "Data preparation",
      intro: "We clipped the inputs to the study area, used WGS 84 / UTM zone 37N, and aligned the rasters to a 100 m grid. Violet outlines mark the WorldPop 2025 pixels flagged during the missing-data check.",
    },
    points: {
      title: "Damage points",
      intro: "Each dot is a UNOSAT damage record. Its color shows the damage class identified from satellite imagery in the 2016 assessment.",
    },
    population: {
      title: "Estimated population",
      intro: "Each 100 × 100 m pixel shows the estimated number of residents in 2025. Pale cyan means fewer residents. Deep purple means 150 or more.",
    },
    health: {
      title: "Health access",
      intro: "Green cells have shorter routes to a hospital or clinic. Red cells have longer routes. Select a cell to highlight its nearest mapped facility.",
      grid: true,
    },
    priority: {
      title: "Reconstruction priority",
      grid: true,
      relief: true,
    },
    damage: {
      title: "Recorded damage",
      intro: "The damage points are summarized within grid cells. Compare the local detail at 100 m with the broader pattern at 250 m.",
      grid: true,
      relief: true,
    },
    stability: {
      title: "Priority check",
      intro: "We tested 1,000 combinations of weights. Each cell shows how often it ranked in the highest-priority 20% of cells with scores.",
      grid: true,
    },
    coverage: {
      title: "Coverage scenarios",
      intro: "Outlined cells are included at the current cap. Raise the cap to add the next eligible cells in priority order.",
      grid: true,
      relief: true,
    },
  };
  const layerLabels = {
    study: "Study area",
    preparation: "Data preparation",
    points: "Damage points",
    population: "Population",
    health: "Health access",
  };
  const damageBands = [
    {min: 41, color: "#6e3c2a", label: "41 or more"},
    {min: 25, color: "#ad7450", label: "25–40"},
    {min: 12, color: "#d8ab63", label: "12–24"},
    {min: 1, color: "#b6d8b3", label: "1–11"},
    {min: 0, color: "#f0f1e9", label: "Zero recorded"},
  ];
  const coverageColors = {included: "#183a45", added: "#753bbd"};
  const priorityColor = "#15353c";
  const missingColor = "#b8a9c6";
  const studyColor = "#d0e5db";
  const qualityColor = "#7b4a9a";
  const pointClasses = [
    {label: "Moderate damage", color: "#e6a20c"},
    {label: "Severe damage", color: "#eb5324"},
    {label: "Destroyed", color: "#851537"},
  ];
  const populationNoData = "#a7adb3";
  const populationBands = [
    {min: 150, color: "#31176e", label: "150 or more"},
    {min: 75, color: "#2444bd", label: "75 to under 150"},
    {min: 50, color: "#148adb", label: "50 to under 75"},
    {min: 25, color: "#1ec6d4", label: "25 to under 50"},
    {min: 10, color: "#92e6ec", label: "10 to under 25"},
    {min: 0, color: "#e2f6fc", label: "Under 10"},
  ];
  const accessBands = [
    {min: 3000, color: "#c63345", label: "3 km or more"},
    {min: 1500, color: "#f79237", label: "1.5 – <3 km"},
    {min: 750, color: "#f3db52", label: "750 m – <1.5 km"},
    {min: 0, color: "#17a674", label: "Under 750 m"},
  ];
  const noRoute = "#9ba9b7";
  const stabilityBands = [
    {min: 95, color: "#275958", label: "95–100%"},
    {min: 50, color: "#548887", label: "50 to under 95%"},
    {min: 1, color: "#9ac2ba", label: "1 to under 50%"},
    {min: 0, color: "#e5eeeb", label: "Under 1%"},
  ];
  const rasterViews = {preparation: walkthrough.quality, population: walkthrough.population};
  const state = {mode: "study", layers: new Set(["study"]), grid: "100", coverage: 10,
    earlierCoverage: null, selected: null, inspected: null,
    hovered: null, roads: true, camera: "relief"};
  const canvas = get("map");
  const surface = get("map-surface");
  const ctx = canvas.getContext("2d");
  const basemap = window.createJobarBasemap(ctx, basemapData);
  const relief = window.createJobarRelief(ctx, data, pointInPolygon, basemap);
  const isRelief = () => modes[state.mode].relief && state.camera === "relief";
  const hasGrid = () => Boolean(modes[state.mode].grid);
  const canInspect = () => hasGrid() || state.mode in rasterViews || state.mode === "points";
  const isLayerMap = () => state.mode === "basemap" || state.mode in layerLabels;
  const inputVisible = (layer) => isLayerMap() && state.layers.has(layer);
  const showsGrid = () => hasGrid() || inputVisible("health");
  const number = (value, decimals = 0) => new Intl.NumberFormat("en-US", {
    minimumFractionDigits: decimals, maximumFractionDigits: decimals,
  }).format(value);
  const percent = (value, decimals = 0) => number(value, decimals) + "%";
  const esc = (value) => String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
  const activeGrid = () => data.grids[state.grid];

  function trace(rings, closed = true) {
    const path = new Path2D();
    for (const ring of rings) {
      if (!ring.length) continue;
      path.moveTo(...ring[0]);
      for (let i = 1; i < ring.length; i += 1) path.lineTo(...ring[i]);
      if (closed) path.closePath();
    }
    return path;
  }

  function bounds(rings) {
    const result = [Infinity, Infinity, -Infinity, -Infinity];
    for (const ring of rings) {
      for (const [x, y] of ring) {
        result[0] = Math.min(result[0], x);
        result[1] = Math.min(result[1], y);
        result[2] = Math.max(result[2], x);
        result[3] = Math.max(result[3], y);
      }
    }
    return result;
  }

  function makeMapFeature(feature) {
    return {...feature, path: trace(feature.rings), box: bounds(feature.rings)};
  }

  const maskPath = trace(data.mask);
  const districts = data.districts.map(makeMapFeature);
  const services = window.createServiceOverlay(ctx, queueDraw, (x, y) =>
    districts.find(d => pointInPolygon(d.rings, x, y))?.name);
  let servicesEnabled = false;
  const mapLabels = [...districts, ...basemap.labels];
  const qualityCounts = [0, 0];
  for (const value of walkthrough.quality.rows.flat()) {
    if (value === 0 || value === 1) qualityCounts[value] += 1;
  }
  for (const grid of Object.values(data.grids)) {
    grid.features = grid.cells.map((cell) => {
      const feature = makeMapFeature(cell);
      feature.marker = cell.score > 0 ? interiorPoint(feature) : null;
      return feature;
    });
    grid.index = new Map(grid.features.map((feature) => [feature.id, feature]));
    grid.eligible = grid.features.filter((feature) => feature.eligible);
    grid.eligibleArea = grid.eligible.reduce((total, cell) => total + cell.area, 0);
  }
  const areaSelect = get("area-select");
  districts.forEach((district, index) => {
    const option = document.createElement("option");
    option.value = String(index);
    option.textContent = district.name;
    areaSelect.append(option);
  });

  let width = 1, height = 1, dpr = 1, fitScale = 1;
  let scale = null, center = [data.extent[2] / 2, data.extent[3] / 2], nextFrame = 0;

  function cellColor(cell) {
    return state.mode === "stability"
      ? bandColor(stabilityBands, cell.stability) : bandColor(damageBands, cell.damage);
  }

  function bandColor(bands, value) {
    return value === null ? missingColor : bands.find((band) => value >= band.min).color;
  }

  function drawRaster(mode, visible) {
    const raster = rasterViews[mode];
    const qualityCheck = mode === "preparation";
    const [left, top] = raster.origin;
    const [xmin, ymin, xmax, ymax] = visible;
    const rows = raster.rows;
    const fromRow = Math.max(0, Math.floor((ymin - top) / 100));
    const toRow = Math.min(rows.length, Math.ceil((ymax - top) / 100));
    const fromCol = Math.max(0, Math.floor((xmin - left) / 100));
    const toCol = Math.min(rows[0].length, Math.ceil((xmax - left) / 100));
    ctx.save();
    ctx.clip(maskPath, "evenodd");
    if (qualityCheck) {
      ctx.fillStyle = "#7b4a9a39";
      ctx.strokeStyle = qualityColor;
      ctx.lineWidth = 0.95 / scale;
    } else {
      ctx.globalAlpha = inputVisible("points") ? 0.56 : 0.91;
    }
    for (let row = fromRow; row < toRow; row += 1) {
      for (let col = fromCol; col < toCol; col += 1) {
        const value = rows[row][col];
        const x = left + col * 100, y = top + row * 100;
        if (qualityCheck) {
          if (value !== 1) continue;
          ctx.fillRect(x, y, 100, 100);
          ctx.strokeRect(x, y, 100, 100);
        } else {
          ctx.fillStyle = value === null || value < 0 ? populationNoData : bandColor(populationBands, value);
          ctx.fillRect(x, y, 100, 100);
        }
      }
    }
    if (state.mode === mode && state.inspected) {
      const {x, y} = state.inspected;
      ctx.globalAlpha = 1;
      ctx.strokeStyle = "#182c34";
      ctx.lineWidth = 1.8 / scale;
      ctx.strokeRect(x, y, 100, 100);
    }
    ctx.restore();
  }

  function drawPoints(visible) {
    const size = Math.min(3.8, 1.13 * Math.sqrt(scale / fitScale));
    const radius = size / scale;
    ctx.save();
    ctx.strokeStyle = "rgba(255,255,255,0.95)";
    ctx.lineWidth = Math.min(0.95, size * 0.235) / scale;
    walkthrough.damagePoints.forEach((group, index) => {
      ctx.fillStyle = pointClasses[index].color;
      for (const [x, y] of group) {
        if (x < visible[0] - radius || y < visible[1] - radius
            || x > visible[2] + radius || y > visible[3] + radius) continue;
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
    });
    ctx.restore();
    if (state.mode !== "points" || !state.inspected) return;
    const {x, y, category} = state.inspected;
    ctx.beginPath();
    ctx.arc(x, y, 5.4 / scale, 0, Math.PI * 2);
    ctx.fillStyle = pointClasses[category].color;
    ctx.fill();
    ctx.strokeStyle = "#fff";
    ctx.lineWidth = 1.8 / scale;
    ctx.stroke();
  }

  function coverageOutline(cell) {
    if (state.mode !== "coverage" || !cell.eligible || cell.threshold > state.coverage) return null;
    return state.earlierCoverage !== null && cell.threshold > state.earlierCoverage
      ? coverageColors.added : coverageColors.included;
  }

  function interiorPoint({box: [left, top, right, bottom], rings}) {
    const y = (top + bottom) / 2, x = (left + right) / 2;
    if (pointInPolygon(rings, x, y)) return [x, y];
    let point = null, longest = 0;
    for (const fraction of [0.5, 0.25, 0.75]) {
      const line = top + (bottom - top) * fraction;
      const crossings = [];
      for (const ring of rings) {
        for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
          const [ax, ay] = ring[j], [bx, by] = ring[i];
          if ((ay > line) !== (by > line)) crossings.push(ax + (bx - ax) * (line - ay) / (by - ay));
        }
      }
      crossings.sort((a, b) => a - b);
      for (let i = 0; i + 1 < crossings.length; i += 2) {
        const length = crossings[i + 1] - crossings[i];
        if (length <= longest) continue;
        longest = length;
        point = [crossings[i] + length / 2, line];
      }
    }
    return point;
  }

  function mapOffset() {
    return [width / 2 - center[0] * scale, height / 2 - center[1] * scale];
  }

  function screenToWorld(x, y) {
    const [tx, ty] = mapOffset();
    return [(x - tx) / scale, (y - ty) / scale];
  }

  function draw() {
    nextFrame = 0;
    if (!scale) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (isRelief()) {
      relief.draw(activeGrid(), state, cellColor, coverageOutline);
      document.querySelector(".north-mark span").style.transform = "rotate(" + relief.northAngle + "rad)";
      return;
    }
    document.querySelector(".north-mark span").style.transform = "";
    ctx.fillStyle = basemap.background;
    ctx.fillRect(0, 0, width, height);
    const [x, y] = mapOffset();
    ctx.translate(x, y);
    ctx.scale(scale, scale);
    const grid = activeGrid();
    const visible = [...screenToWorld(0, 0), ...screenToWorld(width, height)];
    basemap.drawGround(visible, scale);
    const showBoundary = inputVisible("study") || !isLayerMap();
    if (showBoundary) {
      ctx.fillStyle = inputVisible("study") ? "#80bba43b" : "#d5e7d755";
      ctx.fill(maskPath, "evenodd");
    }
    const visibleCells = showsGrid() ? grid.features.filter((cell) => {
      const [left, top, right, bottom] = cell.box;
      return left <= visible[2] && right >= visible[0] && top <= visible[3] && bottom >= visible[1];
    }) : [];
    if (inputVisible("population")) drawRaster("population", visible);
    ctx.strokeStyle = "#5f5a442b";
    ctx.lineWidth = 0.62 / scale;
    for (const cell of visibleCells) {
      if (inputVisible("health")) {
        const color = cell.distance === null ? noRoute : bandColor(accessBands, cell.distance);
        if (inputVisible("population")) {
          ctx.strokeStyle = color;
          ctx.lineWidth = 1.35 / scale;
        } else {
          ctx.fillStyle = color + (inputVisible("points") ? "91" : "df");
          ctx.fill(cell.path, "evenodd");
          ctx.strokeStyle = "#ffffff58";
          ctx.lineWidth = 0.55 / scale;
        }
      } else {
        ctx.fillStyle = cellColor(cell);
        ctx.fill(cell.path, "evenodd");
      }
      ctx.stroke(cell.path);
    }
    if (inputVisible("preparation")) drawRaster("preparation", visible);

    if (state.roads) basemap.drawStreets(scale, inputVisible("population") || showsGrid());
    basemap.fadeEdges();
    if (showBoundary) {
      ctx.strokeStyle = "#528071aa";
      ctx.lineWidth = 1 / scale;
      for (const district of districts) ctx.stroke(district.path);
      ctx.strokeStyle = "#377762";
      ctx.lineWidth = 1.45 / scale;
      ctx.stroke(maskPath);
    }
    if (inputVisible("points")) drawPoints(visible);

    if (state.mode === "priority") {
      ctx.fillStyle = priorityColor;
      ctx.strokeStyle = "#ffffffe0";
      ctx.lineWidth = 0.55 / scale;
      for (const cell of visibleCells) {
        if (!cell.marker) continue;
        const radius = Math.min(5 / scale, Math.sqrt(cell.area) * (0.06 + 0.25 * cell.score));
        if (radius * scale < 0.49) continue;
        ctx.beginPath();
        ctx.arc(...cell.marker, radius, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
    } else if (state.mode === "coverage") {
      for (const cell of visibleCells) {
        const outline = coverageOutline(cell);
        if (!outline) continue;
        ctx.strokeStyle = "#ffffffe5";
        ctx.lineWidth = 1.85 / scale;
        ctx.stroke(cell.path);
        ctx.strokeStyle = outline;
        ctx.lineWidth = 1.05 / scale;
        ctx.stroke(cell.path);
      }
    }
    for (const [id, selection] of [[state.hovered, false], [state.selected, true]]) {
      const feature = hasGrid() && grid.index.get(id);
      if (!feature) continue;
      ctx.strokeStyle = selection ? "#121a1b" : "#fcfff6";
      ctx.lineWidth = (selection ? 2.6 : 1.4) / scale;
      ctx.stroke(feature.path);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    ctx.font = "700 " + (width <= 490 ? 12 : 14) + 'px "Segoe UI", Tahoma, sans-serif';
    ctx.lineJoin = "round";
    services.draw(x, y, scale, width, height, state.mode === "health" ? state.selected : null);
    const placed = [];
    for (const district of mapLabels) {
      let px = x + scale * district.label[0], py = y + scale * district.label[1];
      if (px < 32 || px > width - 32 || py < 11 || py > height - 14) continue;
      if (district.rings && (inputVisible("health") || (servicesEnabled && isLayerMap()))) {
        const [dx, dy] = services.labelOffset(px, py, ctx.measureText(district.name).width / 2,
          (u, v) => u > 32 && u < width - 32 && v > 11 && v < height - 14 &&
            pointInPolygon(district.rings, ...screenToWorld(u, v)));
        px += dx; py += dy;
      }
      if (placed.some(([a, b]) => Math.abs(a - px) < 43 && Math.abs(b - py) < 21)) continue;
      ctx.lineWidth = 3.4;
      ctx.strokeStyle = "#fbfffbdc";
      ctx.strokeText(district.name, px, py);
      ctx.fillStyle = "#29443e";
      ctx.fillText(district.name, px, py);
      placed.push([px, py]);
    }
    updateScaleBar();
  }

  function queueDraw() {
    if (!nextFrame) nextFrame = requestAnimationFrame(draw);
  }

  function updateScaleBar() {
    const maxMetres = (width < 470 ? 59 : 80) / scale;
    const unit = Math.pow(10, Math.floor(Math.log10(maxMetres)));
    const metres = [5, 2, 1].find((factor) => factor * unit <= maxMetres) * unit;
    const bar = get("distance-scale");
    bar.firstElementChild.style.width = (metres * scale) + "px";
    bar.lastElementChild.textContent = metres >= 1000 ? number(metres / 1000) + " km" : number(metres) + " m";
  }

  function fit(box = data.extent) {
    relief.fit(box, box === data.extent);
    const horizontal = box[2] - box[0], vertical = box[3] - box[1];
    const padding = box === data.extent ? 0.88 : 0.66;
    scale = Math.min(fitScale * 8, padding * Math.min(width / horizontal, height / vertical));
    center = [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2];
    queueDraw();
  }

  function constrainCenter() {
    const [left, top, right, bottom] = data.extent;
    center[0] = Math.max(left, Math.min(right, center[0]));
    center[1] = Math.max(top, Math.min(bottom, center[1]));
  }

  function resize() {
    const rect = surface.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const oldFit = fitScale;
    width = rect.width;
    height = rect.height;
    relief.resize(width, height);
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    fitScale = 0.88 * Math.min(width / data.extent[2], height / data.extent[3]);
    if (scale === null) fit();
    else scale = scale * fitScale / oldFit;
    queueDraw();
  }

  function zoom(factor, x = width / 2, y = height / 2) {
    if (isRelief()) {
      relief.zoom(factor, x, y);
      queueDraw();
      return;
    }
    const anchor = screenToWorld(x, y);
    scale = Math.max(fitScale * 0.74, Math.min(fitScale * 10, scale * factor));
    center = [anchor[0] - (x - width / 2) / scale, anchor[1] - (y - height / 2) / scale];
    constrainCenter();
    queueDraw();
  }

  function pointInPolygon(rings, x, y) {
    let inside = false;
    for (const ring of rings) {
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
        const [ax, ay] = ring[i], [bx, by] = ring[j];
        if ((ay > y) !== (by > y) && x < (bx - ax) * (y - ay) / (by - ay) + ax) inside = !inside;
      }
    }
    return inside;
  }

  function findCell(x, y) {
    return activeGrid().features.find((cell) => x >= cell.box[0] && y >= cell.box[1]
      && x <= cell.box[2] && y <= cell.box[3] && pointInPolygon(cell.rings, x, y));
  }

  function cellAt(point) {
    if (!hasGrid()) return null;
    return isRelief() ? relief.find(...point) : findCell(...screenToWorld(...point));
  }

  function inspectAt(point) {
    if (hasGrid()) {
      select(cellAt(point));
      return;
    }
    const [x, y] = screenToWorld(...point);
    let match = null;
    if (state.mode === "points") {
      let limit = 8 / scale;
      walkthrough.damagePoints.forEach((group, category) => {
        for (const [px, py] of group) {
          if (Math.abs(x - px) > limit || Math.abs(y - py) > limit) continue;
          const distance = Math.hypot(x - px, y - py);
          if (distance > limit) continue;
          match = {x: px, y: py, category};
          limit = distance;
        }
      });
    } else if (state.mode in rasterViews && pointInPolygon(data.mask, x, y)) {
      const {origin: [left, top], rows} = rasterViews[state.mode];
      const col = Math.floor((x - left) / 100), row = Math.floor((y - top) / 100);
      const value = rows[row]?.[col];
      if (value !== undefined && (state.mode !== "preparation" || value !== 255)) {
        match = {x: left + col * 100, y: top + row * 100, value};
      }
    }
    state.inspected = match;
    updateDetails();
    queueDraw();
  }

  function coverageCount(grid, value) {
    const selected = grid.eligible.filter((cell) => cell.threshold <= value);
    return {
      count: selected.length,
      area: selected.reduce((total, cell) => total + cell.area, 0),
      damage: selected.reduce((total, cell) => total + cell.damage, 0),
    };
  }

  function stat(value, label) {
    return "<div class='stat'><strong><bdi>" + esc(value) + "</bdi></strong><span>" + esc(label) + "</span></div>";
  }

  function updateOverview() {
    const overview = get("overview");
    overview.hidden = state.mode === "basemap";
    if (overview.hidden) return;
    const grid = activeGrid();
    let values, note;
    if (state.mode === "study") {
      values = [stat(number(districts.length), "Study areas"), stat("2", "Analysis grid sizes")];
      note = "Choose a place in the map toolbar to zoom in. Use Map layers to show the other inputs alongside the study boundaries.";
    } else if (state.mode === "preparation") {
      const [valid, missing] = qualityCounts;
      values = [stat(number(valid), "Pixels with data"), stat(number(missing), "Pixels with NoData")];
      note = percent(100 * missing / (valid + missing), 1) + " of the checked pixels had no population estimate. Those pixels were treated as missing.";
    } else if (state.mode === "points") {
      const counts = walkthrough.damagePoints.map((group) => group.length);
      values = [stat(number(counts.reduce((total, count) => total + count, 0)), "Damage points")];
      note = pointClasses.map(({label}, index) => number(counts[index]) + " " + label.toLowerCase()).join(" · ");
    } else if (state.mode === "population") {
      values = [stat("2025", "Estimate year"), stat("100 m", "Raster pixel size")];
      note = "Select a pixel to read its WorldPop estimate. Gray means the estimate is unavailable. A value of zero is included in the lightest band.";
    } else if (state.mode === "health") {
      const mapped = grid.cells.filter((cell) => cell.distance !== null).length;
      values = [stat(number(mapped), "Cells with distances"), stat(number(grid.cells.length - mapped), "Cells with unavailable distances")];
      note = "Distances follow the road network. Gray means no route distance was available. Mapped locations do not confirm that a facility is open.";
    } else if (state.mode === "stability") {
      const stable = grid.cells.filter((cell) => cell.stability >= 95).length;
      values = [stat(number(1000), "Weight combinations"), stat(number(stable), "Cells in top 20% in at least 95% of runs")];
      note = "Compare the same location at 100 m and 250 m to see whether its priority is consistent at both scales.";
    } else if (state.mode === "priority") {
      values = [stat(number(grid.scored), "Cells with a score"), stat(number(grid.cells.length - grid.scored), "Cells with missing data")];
      note = "The three indicators are scaled from 0 to 1 and each gets one-third of the weight. Select a cell to see what drove its score.";
    } else if (state.mode === "damage") {
      values = [stat(number(grid.damageRecords), "Damage records"), stat(number(grid.damagedCells), "Cells with recorded damage")];
      note = "Zero indicates no damage record in the available 2016 assessment.";
    } else {
      const summary = coverageCount(grid, state.coverage);
      values = [stat(number(summary.count), "Selected cells"), stat(number(summary.area / 10000, 1), "Hectares selected")];
      if (state.earlierCoverage !== null) {
        const old = coverageCount(grid, state.earlierCoverage);
        note = "Added " + number(summary.count - old.count) + " cells compared with the "
          + percent(state.earlierCoverage) + " cap.";
      } else {
        note = "Coverage is based on " + number(grid.eligibleArea / 10000, 1)
          + " hectares across " + number(grid.eligible.length) + " eligible cells. "
          + number(grid.damageWithoutScore) + " damaged cells have incomplete data.";
      }
    }
    overview.innerHTML = "<div class='stat-grid'>" + values.join("") + "</div><p class='data-note'>" + esc(note) + "</p>";
  }

  function updateLegend() {
    const legend = get("legend");
    const below = get("health-legend-mobile");
    below.hidden = state.mode !== "health" && state.mode !== "population";
    legend.hidden = state.mode === "basemap";
    if (legend.hidden) return;
    const row = (label, style, kind = "") =>
      "<div class='legend-row'><i aria-hidden='true' class='swatch " + kind + "' style='" +
      style + "'></i>" + esc(label) + "</div>";
    const bandRows = (bands) => bands.map(({color, label}) => row(label, "background:" + color)).join("");
    const outline = (label, color) => row(label, "--outline:" + color, "swatch-outline");
    const missing = row("No data", "background:" + missingColor);
    let title = "Damage records per cell";
    let colors = bandRows(damageBands);
    let extra = "";
    if (state.mode === "study") {
      title = "Study boundary";
      colors = row("Area included in the study", "background:" + studyColor + ";border-color:#377762");
    } else if (state.mode === "preparation") {
      title = "WorldPop 2025 check";
      colors = outline("Pixel has NoData", qualityColor);
    } else if (state.mode === "points") {
      title = "Recorded damage class";
      colors = pointClasses.map(({color, label}) =>
        row(label, "background:" + color + ";box-shadow:0 0 0 1px #1235", "swatch-point")).join("");
    } else if (state.mode === "population") {
      title = "Estimated people per pixel";
      colors = bandRows([...populationBands].reverse()) + row("No data", "background:" + populationNoData);
    } else if (state.mode === "health") {
      title = inputVisible("population") ? "Distance · borders" : "Road distance";
      const bands = [...accessBands].reverse();
      colors = inputVisible("population")
        ? bands.map(({color, label}) => outline(label, color)).join("") + outline("Unavailable", noRoute)
        : bandRows(bands) + row("Unavailable", "background:" + noRoute);
    } else if (state.mode === "stability") {
      title = "Runs in the top 20%";
      colors = bandRows(stabilityBands) + missing;
    } else if (state.mode === "priority") {
      extra = isRelief()
        ? "Taller columns show higher priority."
        : row("Larger dots show higher priority", "background:" + priorityColor, "swatch-point");
    } else if (state.mode === "coverage") {
      extra = row(state.earlierCoverage === null ? "Included at this cap" : "Previously included",
        "--outline:" + coverageColors.included, "swatch-outline");
      if (state.earlierCoverage !== null) {
        extra += row("Newly included", "--outline:" + coverageColors.added, "swatch-outline");
      }
    } else if (isRelief()) {
      extra = "Damage heights use a square-root scale.";
    }
    legend.innerHTML = "<h3>" + title + "</h3><div class='legend-colors'>" + colors + "</div>" +
      (extra ? "<div class='legend-note'>" + extra + "</div>" : "");
    legend.classList.toggle("health-legend", !below.hidden);
    if (!below.hidden) below.innerHTML = legend.innerHTML;
  }

  function displayMetric(value, decimals = 0, suffix = "") {
    return value === null ? "Unavailable" : number(value, decimals) + suffix;
  }

  function facts(rows) {
    return "<dl class='facts'>" + rows.map(([key, value]) =>
      "<div><dt>" + esc(key) + "</dt><dd>" + esc(value) + "</dd></div>").join("") + "</dl>";
  }

  function updateDetails() {
    get("selection").hidden = !canInspect();
    const input = state.inspected;
    if (!hasGrid()) {
      const isPointView = state.mode === "points";
      get("selection-title").textContent = isPointView ? "Point details" : "Pixel details";
      get("clear-cell").hidden = !input;
      if (!input) {
        get("cell-details").innerHTML = "<p class='muted'>Select a " + (isPointView ? "damage point" : "pixel") + " on the map.</p>";
        return;
      }
      if (isPointView) {
        get("cell-details").innerHTML = facts([["Damage class", pointClasses[input.category].label],
          ["Source", "UNOSAT 2016 assessment"]]);
      } else if (state.mode === "population") {
        get("cell-details").innerHTML = facts([["Estimated people", displayMetric(input.value < 0 ? null : input.value, 2)],
          ["Pixel size", "100 m × 100 m"]]);
      } else {
        get("cell-details").innerHTML = facts([["WorldPop data", input.value === 1 ? "NoData" : "Present"],
          ["Pixel size", "100 m × 100 m"]]);
      }
      return;
    }
    get("selection-title").textContent = "Cell details";
    const cell = activeGrid().index.get(state.selected);
    get("clear-cell").hidden = !cell;
    if (!cell) {
      get("cell-details").innerHTML = "<p class='muted'>Select a cell on the map to see its details.</p>";
      return;
    }
    const heading = "<div class='selection-code'><bdi>" + esc(cell.id) + "</bdi><span>" + state.grid + " m</span></div>";
    let body = "";
    if (state.mode === "health") {
      const site = services.destination(cell.id);
      body = facts([["Road distance", displayMetric(cell.distance === null ? null : cell.distance / 1000, 2, " km")],
        ["Nearest facility", site ? site.label : "Unavailable"],
        ...(site?.district ? [["Facility area", site.district]] : [])]);
    } else if (state.mode === "stability") {
      body = facts([["Runs in the top 20%", displayMetric(cell.stability, 1, "%")],
        ["Baseline priority score", displayMetric(cell.score === null ? null : 100 * cell.score, 1, " / 100")]]);
    } else if (state.mode === "damage") {
      body = "<div class='score-line'><strong>" + number(cell.damage) + "</strong> damage records</div>"
        + facts([["Destroyed", number(cell.destroyed)], ["Severe damage", number(cell.severe)], ["Moderate damage", number(cell.moderate)]]);
    } else {
      const score = cell.score === null
        ? "<p class='data-note'>This cell has incomplete data, so a priority score is unavailable.</p>"
        : "<div class='score-line'><strong><bdi>" + number(cell.score * 100, 1) + "</bdi></strong> out of 100</div>";
      body = score + facts([["Damage records", number(cell.damage)], ["Estimated residents", displayMetric(cell.population)],
        ["Distance to health care", displayMetric(cell.distance === null ? null : cell.distance / 1000, 2, " km")]]);
      if (state.mode === "coverage") {
        const status = cell.eligible
          ? cell.threshold <= state.coverage ? "Included at the current coverage cap." : "Included from a coverage cap of " + percent(cell.threshold, 2) + "."
          : cell.damage > 0 ? "This cell has recorded damage and incomplete indicators." : "This cell has no recorded damage.";
        body += "<p class='data-note'>" + esc(status) + "</p>";
      }
      if (state.mode === "priority" && cell.damage === 0) {
        body += "<p class='data-note'>The 2016 assessment contains zero damage records for this cell. Coverage scenarios require recorded damage.</p>";
      }
      if (cell.score > 0 && cell.parts.every((part) => part !== null)) {
        const names = ["Damage", "Population", "Health access"];
        body += "<p class='driver-title'>Contribution to the score</p>" + cell.parts.map((part, index) => {
          const share = 100 * part / cell.score;
          return "<div class='driver'><span>" + esc(names[index]) + "</span><div class='bar' aria-hidden='true'><i style='width:"
            + share + "%'></i></div><bdi>" + percent(share) + "</bdi></div>";
        }).join("");
      }
    }
    get("cell-details").innerHTML = heading + body;
  }

  function updateView() {
    get("panel-title").textContent = modes[state.mode].title;
    get("map-title").textContent = isLayerMap() ? "Jobar and Eastern Ghouta" : modes[state.mode].title;
    get("panel-intro").textContent = state.mode === "priority"
      ? (isRelief() ? "Taller columns" : "Larger dots") +
        " show higher priority based on damage, estimated population, and access to health care."
      : modes[state.mode].intro;
    get("orbit-controls").hidden = !isRelief();
    get("distance-scale").hidden = isRelief();
    get("scale-picker").hidden = !showsGrid();
    get("camera-picker").hidden = !modes[state.mode].relief;
    const visible = Object.entries(layerLabels).filter(([layer]) => inputVisible(layer));
    const layers = get("visible-layers");
    layers.hidden = !isLayerMap();
    const showServices = servicesEnabled && isLayerMap();
    services.sync(inputVisible("health"), showServices);
    get("services-toggle").setAttribute("aria-pressed", String(showServices));
    const labels = visible.map(([, label]) => label);
    if (showServices) labels.push("Services");
    layers.textContent = labels.join(" · ") || "Local basemap";
    get("health-key").hidden = !inputVisible("health");
    get("health-key").innerHTML = services.key;
    if (inputVisible("health") && inputVisible("population") && state.mode === "health") {
      get("panel-intro").textContent = "Borders show road distance from green (near) to red (far). Cyan to purple shading shows population. Turn off Population to see filled distance cells.";
    }
    if (showServices && state.mode === "basemap") {
      get("panel-title").textContent = "Mapped services";
      get("panel-intro").textContent = "Select a marker to see its type and area. Zoom in to separate nearby locations.";
    }
    get("layer-details-control").hidden = visible.length < 2;
    const details = get("layer-details");
    details.replaceChildren(...visible.map(([layer, label]) => new Option(label, layer)));
    details.value = state.mode;
    const mapFeature = state.mode === "points" ? "point" : hasGrid() ? "cell" : "pixel";
    get("map-hint").textContent = isRelief()
      ? "Drag to rotate and tilt. Select a column for details."
      : "Drag to pan." + (canInspect() ? " Select a " + mapFeature + " to see its details." : "");
    if (showServices || inputVisible("health")) get("map-hint").textContent += " Select a marker for its type and area.";
    canvas.setAttribute("aria-label", isRelief()
      ? "Interactive 3D map. Use arrow keys to rotate or tilt, plus or minus to zoom, and Enter to select the center."
      : "Interactive map. Use arrow keys to pan and plus or minus to zoom."
        + (canInspect() ? " Press Enter to select the " + mapFeature + " at the center." : ""));
    const coverageMode = state.mode === "coverage";
    get("coverage-controls").hidden = !coverageMode;
    document.querySelectorAll("[data-layer]").forEach((button) =>
      button.setAttribute("aria-pressed", String(inputVisible(button.dataset.layer))));
    document.querySelectorAll("[data-mode]").forEach((button) =>
      button.setAttribute("aria-pressed", String(button.dataset.mode === state.mode)));
    document.querySelectorAll("[data-grid]").forEach((button) =>
      button.setAttribute("aria-pressed", String(button.dataset.grid === state.grid)));
    document.querySelectorAll("[data-camera]").forEach((button) =>
      button.setAttribute("aria-pressed", String(button.dataset.camera === state.camera)));
    document.querySelectorAll("[data-coverage]").forEach((button) =>
      button.setAttribute("aria-pressed", String(Number(button.dataset.coverage) === state.coverage)));
    get("coverage-range").value = String(state.coverage);
    get("coverage-range").setAttribute("aria-valuetext", number(state.coverage) + " percent");
    get("coverage-value").value = percent(state.coverage);
    updateOverview();
    updateLegend();
    updateDetails();
    queueDraw();
  }

  function select(cell) {
    state.selected = cell ? cell.id : null;
    state.inspected = null;
    updateDetails();
    queueDraw();
  }

  function showMode(mode) {
    state.mode = mode;
    state.hovered = state.inspected = null;
    canvas.style.cursor = "grab";
    updateView();
  }

  get("services-toggle").addEventListener("click", () => {
    servicesEnabled = !isLayerMap() || !servicesEnabled;
    if (!isLayerMap()) showMode([...state.layers].at(-1) || "basemap");
    else updateView();
  });
  document.querySelectorAll("[data-layer]").forEach((button) => button.addEventListener("click", () => {
    const layer = button.dataset.layer;
    if (inputVisible(layer)) {
      state.layers.delete(layer);
      const focused = state.mode === layer ? [...state.layers].at(-1) || "basemap" : state.mode;
      showMode(focused);
    } else {
      state.layers.add(layer);
      showMode(layer);
    }
  }));
  get("layer-details").addEventListener("change", (event) => showMode(event.target.value));
  document.querySelectorAll("[data-mode]").forEach((button) => button.addEventListener("click", () =>
    showMode(button.dataset.mode)));
  document.querySelectorAll("[data-grid]").forEach((button) => button.addEventListener("click", () => {
    if (state.grid === button.dataset.grid) return;
    state.grid = button.dataset.grid;
    state.selected = state.hovered = null;
    state.earlierCoverage = null;
    updateView();
  }));
  document.querySelectorAll("[data-camera]").forEach((button) => button.addEventListener("click", () => {
    state.camera = button.dataset.camera;
    state.hovered = null;
    updateView();
  }));

  function setCoverage(value, previous) {
    state.coverage = value;
    state.earlierCoverage = value > previous ? previous : null;
    updateView();
  }
  document.querySelectorAll("[data-coverage]").forEach((button) => button.addEventListener("click", () =>
    setCoverage(Number(button.dataset.coverage), state.coverage)));
  const range = get("coverage-range");
  const mobile = window.matchMedia("(max-width: 780px)");
  const coverageControls = get("coverage-controls");
  function placeCoverageControls() {
    if (mobile.matches) get("mobile-controls").append(coverageControls);
    else document.querySelector(".panel-head").after(coverageControls);
  }
  mobile.addEventListener("change", placeCoverageControls);
  placeCoverageControls();
  let rangeStart = null;
  range.addEventListener("input", () => {
    if (rangeStart === null) rangeStart = state.coverage;
    setCoverage(Number(range.value), rangeStart);
  });
  range.addEventListener("change", () => { rangeStart = null; });
  get("clear-cell").addEventListener("click", () => select(null));
  get("roads-toggle").addEventListener("change", (event) => { state.roads = event.target.checked; queueDraw(); });
  get("zoom-in").addEventListener("click", () => zoom(1.3));
  get("zoom-out").addEventListener("click", () => zoom(1 / 1.3));
  get("rotate-left").addEventListener("click", () => { relief.rotate(-0.27); queueDraw(); });
  get("rotate-right").addEventListener("click", () => { relief.rotate(0.27); queueDraw(); });
  get("reset-map").addEventListener("click", () => { areaSelect.value = ""; fit(); });
  areaSelect.addEventListener("change", () => { fit(areaSelect.value === "" ? data.extent : districts[Number(areaSelect.value)].box); });

  const dialog = get("about-dialog");
  for (const id of ["about-open", "sources-open"]) get(id).addEventListener("click", () => dialog.showModal());
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });

  function pointerXY(event) {
    const rect = canvas.getBoundingClientRect();
    return [event.clientX - rect.left, event.clientY - rect.top];
  }
  let drag = null;
  const pointers = new Map();
  let pinch = null;
  function pinchMeasurement() {
    const [a, b] = pointers.values();
    return {distance: Math.hypot(a[0] - b[0], a[1] - b[1]),
      middle: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]};
  }

  canvas.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    const point = pointerXY(event);
    pointers.set(event.pointerId, point);
    canvas.setPointerCapture(event.pointerId);
    if (pointers.size === 1) drag = {point, center: [...center], last: point, pan: event.shiftKey, moved: false};
    if (pointers.size === 2) {
      pinch = pinchMeasurement();
      drag = null;
    }
  });
  canvas.addEventListener("pointermove", (event) => {
    const point = pointerXY(event);
    if (pointers.has(event.pointerId)) pointers.set(event.pointerId, point);
    if (pointers.size === 2 && pinch) {
      const current = pinchMeasurement();
      if (pinch.distance > 0 && current.distance > 0) zoom(current.distance / pinch.distance, ...current.middle);
      pinch = current;
      return;
    }
    if (drag) {
      const dx = point[0] - drag.point[0], dy = point[1] - drag.point[1];
      drag.moved ||= Math.hypot(dx, dy) > 4;
      if (drag.moved) {
        canvas.classList.add("dragging");
        if (isRelief()) {
          const [moveX, moveY] = [point[0] - drag.last[0], point[1] - drag.last[1]];
          if (drag.pan) relief.pan(moveX, moveY);
          else relief.rotate(moveX * 0.008, moveY * -0.007);
          drag.last = point;
        } else {
          center = [drag.center[0] - dx / scale, drag.center[1] - dy / scale];
          constrainCenter();
        }
        queueDraw();
      }
      return;
    }
    if (pointers.size) return;
    if (services.hover(point)) {
      canvas.style.cursor = "pointer";
      if (state.hovered) { state.hovered = null; queueDraw(); }
      return;
    }
    const cell = cellAt(point);
    const id = cell ? cell.id : null;
    if (id !== state.hovered) {
      state.hovered = id;
      queueDraw();
    }
    canvas.style.cursor = id ? "pointer" : "grab";
  });
  function pointerEnd(event, cancelled = false) {
    if (!pointers.has(event.pointerId)) return;
    pointers.delete(event.pointerId);
    if (drag && !drag.moved && !cancelled && !services.click(pointerXY(event)) && canInspect()) inspectAt(pointerXY(event));
    drag = null;
    pinch = null;
    canvas.classList.remove("dragging");
  }
  canvas.addEventListener("pointerup", pointerEnd);
  canvas.addEventListener("pointercancel", (event) => pointerEnd(event, true));
  canvas.addEventListener("pointerleave", () => { services.hover(null); state.hovered = null; queueDraw(); });
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    zoom(event.deltaY > 0 ? 1 / 1.16 : 1.16, ...pointerXY(event));
  }, {passive: false});
  canvas.addEventListener("keydown", (event) => {
    const step = 45 / scale;
    const actions = {
      "+": () => zoom(1.25), "=": () => zoom(1.25), "-": () => zoom(0.8),
      ArrowLeft: () => { if (isRelief()) relief.rotate(-0.19); else center[0] -= step; },
      ArrowRight: () => { if (isRelief()) relief.rotate(0.19); else center[0] += step; },
      ArrowUp: () => { if (isRelief()) relief.rotate(0, 0.10); else center[1] -= step; },
      ArrowDown: () => { if (isRelief()) relief.rotate(0, -0.10); else center[1] += step; },
      Enter: () => { if (canInspect()) inspectAt([width / 2, height / 2]); },
      Home: () => fit(), Escape: () => select(null),
    };
    if (!actions[event.key]) return;
    event.preventDefault();
    actions[event.key]();
    constrainCenter();
    queueDraw();
  });

  new ResizeObserver(resize).observe(surface);
  resize();
  updateView();
})();
