"use strict";

// Display layer only. Both grids use the destinations saved by the ArcMap analysis.
window.createServiceOverlay = function (ctx, redraw, districtAt) {
  const {points, nearest} = window.JOBAR_SERVICES;
  const byId = id => document.getElementById(id);
  const groups = [
    ["Hospitals", "#1746aa", "H", "hospital"],
    ["Clinics", "#7724ac", "+", "clinic"],
    ["Pharmacies", "#00684e", "Rx", "pharmacy"],
    ["Education", "#c82276", "", "school"],
    ["Parks & sports", "#008eac", "", "park pitch swimming_pool playground sports_centre fitness_centre zoo"],
    ["Food & markets", "#d74f08", "", "bakery butcher cafe restaurant marketplace fast_food convenience supermarket"],
    ["Shops", "#964a1c", "", "clothes computer_shop mobile_phone_shop furniture_shop stationery car_dealership"],
    ["Public services", "#ae8500", "", "post_office post_box courthouse community_centre toilet graveyard"],
    ["Infrastructure", "#35485e", "", "water_tower tower comms_tower fountain"],
    ["Other places", "#7166ce", "", "monument camp_site chalet"],
  ].map(([label, color, symbol, kinds], index) => ({
    label, color, symbol, kinds: kinds.split(" "), medical: index < 2, count: 0, enabled: true
  }));
  const typeName = kind => kind.replace(/_/g, " ").replace(/^./, c => c.toUpperCase());
  const sites = new Map();
  const features = points.map(p => {
    const group = groups.find(g => g.kinds.includes(p.kind));
    group.count++;
    const label = typeName(p.kind) + (group.medical ? " " + group.count : "");
    const feature = {...p, group, label, district: districtAt(p.x, p.y)};
    if (group.medical) sites.set(p.key, feature);
    return feature;
  }).sort((a, b) => groups.indexOf(a.group) - groups.indexOf(b.group));
  const panel = byId("service-panel"), tip = byId("service-tip"), filter = byId("service-type");
  const quick = byId("pharmacies"), note = byId("service-note");
  const icon = g => '<i class="service-icon" style="background:' + g.color + '">' + g.symbol + '</i>';
  filter.add(new Option("All service types", ""));
  for (const kind of [...new Set(points.map(p => p.kind))].sort()) {
    filter.add(new Option(typeName(kind) + " (" + points.filter(p => p.kind === kind).length + ")", kind));
  }
  let health = false, services = false, filtered = [], markers = [], pinned = null, hovered = null;
  const shown = feature => (health && feature.group.medical) ||
    (services && (filter.value ? filter.value === feature.kind : feature.group.enabled));
  function refresh() {
    filtered = features.filter(shown);
    pinned = hovered = null;
    tip.hidden = true;
    markers = [];
    panel.hidden = !services;
    quick.setAttribute("aria-pressed", String(filter.value === "pharmacy"));
    for (const group of groups) {
      group.button.disabled = health && group.medical;
      const count = filtered.filter(p => p.group === group).length;
      group.button.setAttribute("aria-pressed", String(count > 0));
      group.button.querySelector("b").textContent = count || group.count;
    }
    note.textContent = (health ? "Hospitals and clinics stay visible with Health access. " : "") +
      "Service filters only change the display.";
    redraw();
  }
  for (const g of groups) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.innerHTML = icon(g) + "<span>" + g.label + "</span><b></b>";
    g.button = btn;
    btn.addEventListener("click", () => {
      if (filter.value) {
        for (const group of groups) group.enabled = group.kinds.includes(filter.value);
        filter.value = "";
      }
      g.enabled = !g.enabled;
      refresh();
    });
    byId("service-groups").append(btn);
  }
  byId("all-services").addEventListener("click", () => {
    filter.value = "";
    for (const g of groups) g.enabled = true;
    refresh();
  });
  quick.addEventListener("click", () => {
    filter.value = filter.value === "pharmacy" ? "" : "pharmacy";
    refresh();
  });
  filter.addEventListener("change", () => {
    if (!filter.value) for (const g of groups) g.enabled = true;
    refresh();
  });
  function showTip(marker) {
    tip.hidden = !marker;
    if (!marker) return;
    const {p, x, y, r} = marker;
    tip.textContent = p.label + (p.district ? " · " + p.district : "");
    tip.style.borderLeftColor = p.group.color;
    tip.style.left = Math.max(5, Math.min(x - tip.offsetWidth / 2, tip.parentElement.clientWidth - tip.offsetWidth - 5)) + "px";
    tip.style.top = (y > tip.offsetHeight + r + 12 ? y - r - tip.offsetHeight - 7 : y + r + 7) + "px";
  }
  function hit(point) {
    if (!point) return null;
    let best, distance = Infinity;
    for (const m of markers) {
      const d = Math.hypot(point[0] - m.x, point[1] - m.y);
      if (d <= m.r + 2 && d < distance) { best = m; distance = d; }
    }
    return best;
  }
  function draw(tx, ty, scale, width, height, selected) {
    markers = [];
    if (!filtered.length) return;
    const target = health && nearest[selected];
    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const p of filtered) {
      const ax = tx + p.x * scale, ay = ty + p.y * scale;
      if (ax < 0 || ax > width || ay < 0 || ay > height) continue;
      const r = p.group.symbol ? (width < 500 ? 8 : 10) : Math.min(6, 1.9 + 17 * scale);
      let x = ax, y = ay;
      // Move only the symbol when crowded. Keep a leader to the mapped location.
      const step = p.group.symbol ? 5 : 2.8;
      for (let i = 1; i < (p.group.symbol ? 100 : 20); i++) {
        if (!markers.some(m => Math.abs(x - m.x) < 24 && Math.hypot(x - m.x, y - m.y) < r + m.r + 1.4)) break;
        x = ax + step * Math.sqrt(i) * Math.cos(i * 2.4);
        y = ay + step * Math.sqrt(i) * Math.sin(i * 2.4);
      }
      markers.push({x, y, r, p});
      if (x !== ax) {
        ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(x, y);
        ctx.strokeStyle = p.group.symbol ? "#1b253e99" : "#1b253e66"; ctx.lineWidth = 1; ctx.stroke();
      }
    }
    for (let i = markers.length - 1; i >= 0; i--) {
      const {x, y, r, p} = markers[i];
      const symbol = p.group.symbol;
      ctx.beginPath(); ctx.arc(x, y, r, 0, 2 * Math.PI);
      ctx.fillStyle = p.group.color; ctx.fill();
      ctx.strokeStyle = "#fff"; ctx.lineWidth = symbol ? 2 : 1; ctx.stroke();
      if (symbol) {
        ctx.font = "bold " + (symbol === "+" ? r * 1.8 : symbol === "Rx" ? r : r * 1.25) + "px Arial";
        ctx.fillStyle = "#fff"; ctx.fillText(symbol, x, y + 0.7);
      }
      if (target === p.key) {
        ctx.beginPath(); ctx.arc(x, y, r + 3, 0, 2 * Math.PI);
        ctx.strokeStyle = "#101d30"; ctx.lineWidth = 3; ctx.stroke();
      }
    }
    ctx.restore();
    showTip(markers.find(m => m.p === (hovered || pinned)));
  }
  return {
    draw,
    labelOffset(x, y, halfWidth, inside) {
      if (!markers.length) return [0, 0];
      let best = [0, 0], cost = Infinity;
      for (let i = 0; i < 130; i++) {
        const d = 6 * Math.sqrt(i), dx = d * Math.cos(i * 2.4), dy = d * Math.sin(i * 2.4);
        if (d >= cost) break;
        if (i && !inside(x + dx, y + dy)) continue;
        let score = d;
        for (const m of markers) {
          if (Math.abs(m.x - x - dx) < halfWidth + m.r + 1 && Math.abs(m.y - y - dy) < 9 + m.r)
            score += m.p.group.symbol ? 200 : 15;
        }
        if (score < cost) { best = [dx, dy]; cost = score; }
      }
      return best;
    },
    sync(showHealth, showServices) {
      health = showHealth;
      services = showServices;
      refresh();
    },
    hover(point) {
      const marker = hit(point);
      hovered = marker?.p;
      showTip(marker || (pinned && markers.find(m => m.p === pinned)));
      return Boolean(marker);
    },
    click(point) {
      const marker = hit(point);
      hovered = null;
      pinned = marker && pinned !== marker.p ? marker.p : null;
      showTip(pinned && marker);
      return Boolean(marker);
    },
    destination(id) { return sites.get(nearest[id]); },
    key: groups.slice(0, 2).map(g => '<div class="legend-row">' + icon(g) + g.label + " (" + g.count + ")</div>").join("")
  };
};
