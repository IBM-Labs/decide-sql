// Copyright IBM Corp. 2026
// SPDX-License-Identifier: Apache-2.0

// Small SVG line charts (reliability diagram, threshold curve, label planner) in Carbon's data-visualization style:
// hairline solid grid, 2px lines, 8px markers with a surface ring, and a crosshair tooltip on hover.

const NS = "http://www.w3.org/2000/svg";
const SPECS = new Map();
let nextId = 1;

const GRID = "#e0e0e0", AXIS = "#8d8d8d", INK2 = "#525252";

export function lineChart({ width = 460, height = 300, xMax = 1, yMax = 1, xLabel = "", yLabel = "", xTicks, yTicks,
  series = [], diagonal = false, marker = null, pad = { l: 44, r: 12, t: 10, b: 40 }, fmtX = fmtTick, fmtY = fmtTick } = {}) {
  const W = width - pad.l - pad.r, H = height - pad.t - pad.b;
  const X = (x) => pad.l + (x / xMax) * W, Y = (y) => pad.t + H - (Math.min(y, yMax) / yMax) * H;
  const parts = [];
  xTicks = xTicks || ticks(xMax);
  yTicks = yTicks || ticks(yMax);
  for (const t of yTicks) {
    parts.push(`<line x1="${pad.l}" x2="${pad.l + W}" y1="${Y(t)}" y2="${Y(t)}" stroke="${t === 0 ? AXIS : GRID}" stroke-width="1" shape-rendering="crispEdges"/>`);
    parts.push(`<text x="${pad.l - 8}" y="${Y(t) + 4}" text-anchor="end" font-size="11" fill="${INK2}">${fmtY(t)}</text>`);
  }
  for (const t of xTicks) parts.push(`<text x="${X(t)}" y="${pad.t + H + 16}" text-anchor="middle" font-size="11" fill="${INK2}">${fmtX(t)}</text>`);
  if (diagonal) parts.push(`<line x1="${X(0)}" y1="${Y(0)}" x2="${X(xMax)}" y2="${Y(yMax)}" stroke="${AXIS}" stroke-width="1" stroke-dasharray="4 4"/>`);
  if (marker != null) parts.push(`<line x1="${X(marker)}" x2="${X(marker)}" y1="${pad.t}" y2="${pad.t + H}" stroke="#161616" stroke-opacity=".5" stroke-dasharray="3 3"/>`);
  const clean = series.map((s) => ({ ...s, points: s.points.filter((p) => p[1] != null && isFinite(p[1])) }));
  for (const s of clean) {
    if (!s.points.length) continue;
    const d = s.points.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ");
    parts.push(`<path d="${d}" fill="none" stroke="${s.color}" stroke-width="${s.width || 2}" ${s.dash ? `stroke-dasharray="${s.dash}"` : ""} stroke-linejoin="round" stroke-linecap="round" opacity="${s.opacity || 1}"/>`);
    if (s.dots) for (const p of s.points) parts.push(`<circle cx="${X(p[0]).toFixed(1)}" cy="${Y(p[1]).toFixed(1)}" r="${s.dots}" fill="${s.color}" stroke="#ffffff" stroke-width="2"/>`);
  }
  if (xLabel) parts.push(`<text x="${pad.l + W / 2}" y="${height - 6}" text-anchor="middle" font-size="12" fill="${INK2}">${xLabel}</text>`);
  if (yLabel) parts.push(`<text transform="translate(12,${pad.t + H / 2}) rotate(-90)" text-anchor="middle" font-size="12" fill="${INK2}">${yLabel}</text>`);
  const id = `c${nextId++}`;
  SPECS.set(id, { series: clean.filter((s) => s.name), X, Y, pad, W, H, width, height, xMax, fmtTipX: fmtX });
  if (SPECS.size > 40) SPECS.delete(SPECS.keys().next().value);
  parts.push(`<line class="xhair" x1="0" x2="0" y1="${pad.t}" y2="${pad.t + H}" stroke="#161616" stroke-width="1" visibility="hidden"/>`);
  parts.push(`<rect class="hit" x="${pad.l}" y="${pad.t}" width="${W}" height="${H}" fill="transparent"/>`);
  return `<div class="chart" data-chart="${id}"><svg viewBox="0 0 ${width} ${height}" width="100%" xmlns="${NS}" role="img">${parts.join("")}</svg><div class="chart-tip hidden"></div></div>`;
}

// the hover layer: nearest x across the named series, a crosshair, and the values in a tooltip
function onMove(e) {
  const chart = e.target.closest?.(".chart[data-chart]");
  document.querySelectorAll(".chart .chart-tip:not(.hidden)").forEach((t) => { if (!chart || !chart.contains(t)) hide(t.parentElement); });
  if (!chart) return;
  const spec = SPECS.get(chart.dataset.chart);
  if (!spec || !spec.series.length) return;
  const svg = chart.querySelector("svg"), r = svg.getBoundingClientRect();
  const sx = ((e.clientX - r.left) / r.width) * spec.width, sy = ((e.clientY - r.top) / r.height) * spec.height;
  if (sx < spec.pad.l - 4 || sx > spec.pad.l + spec.W + 4 || sy < spec.pad.t - 4 || sy > spec.pad.t + spec.H + 4) { hide(chart); return; }
  const xs = [...new Set(spec.series.flatMap((s) => s.points.map((p) => p[0])))].sort((a, b) => a - b);
  if (!xs.length) return;
  const x = xs.reduce((best, v) => (Math.abs(spec.X(v) - sx) < Math.abs(spec.X(best) - sx) ? v : best), xs[0]);
  const rows = spec.series.map((s) => [s, s.points.find((p) => p[0] === x)]).filter(([, p]) => p);
  const xh = chart.querySelector(".xhair");
  xh.setAttribute("x1", spec.X(x)); xh.setAttribute("x2", spec.X(x)); xh.setAttribute("visibility", "visible");
  const tip = chart.querySelector(".chart-tip");
  tip.innerHTML = `<div><b>${spec.fmtTipX(x)}</b></div>` + rows.map(([s, p]) => `<div><i style="background:${s.color}"></i>${s.name}: <b>${fmtVal(p[1])}</b></div>`).join("");
  tip.style.left = `${(spec.X(x) / spec.width) * 100}%`;
  tip.style.top = `${(Math.min(...rows.map(([, p]) => spec.Y(p[1]))) / spec.height) * 100}%`;
  tip.classList.remove("hidden");
}
function hide(chart) {
  chart.querySelector(".chart-tip")?.classList.add("hidden");
  chart.querySelector(".xhair")?.setAttribute("visibility", "hidden");
}
document.addEventListener("mousemove", onMove);

function ticks(max) {
  if (max <= 1) return [0, 0.25, 0.5, 0.75, 1].filter((t) => t <= max + 1e-9);
  const raw = max / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const out = [];
  for (let t = 0; t <= max + 1e-9; t += step) out.push(+t.toFixed(10));
  return out;
}
function fmtTick(t) { return Number.isInteger(t) ? t.toLocaleString() : String(+t.toFixed(2)); }
function fmtVal(v) { return Number.isInteger(v) ? v.toLocaleString() : (+v).toFixed(v >= 10 ? 1 : 2); }

// items: [color, label, "dash" | "dot" | undefined]
export function legend(items) {
  return `<div class="legend">${items.map(([c, l, kind]) => `<span><i class="${kind === "dot" ? "dot" : ""}" style="background:${kind === "dash" ? `repeating-linear-gradient(90deg,${c} 0 4px,transparent 4px 7px)` : c}"></i>${l}</span>`).join("")}</div>`;
}
