/* Shared: header and footer, data loading, formatting, team colors, tooltip, small SVG charts. */

const SEASON = 2026;
const OWNER_NAME = "Diego Garcia";
const OWNER_SITE = "https://diegofgarcia.com";
const REPO_URL = "https://github.com/DiegoFranGarcia/cfp-predictor-2026";

const PAGES = [["index.html", "Forecast"], ["ratings.html", "Ratings"], ["method.html", "Method"]];

function renderChrome() {
  const here = document.body.dataset.page;
  const header = document.querySelector("#site-header");
  if (header) {
    header.className = "site-header";
    header.innerHTML = `<div class="wrap">
      <a class="wordmark" href="./">CFP Predictor <span>2026</span></a>
      <nav class="nav" aria-label="Pages">${PAGES.map(([href, name]) =>
        `<a href="${href === "index.html" ? "./" : href}"${here === href ? ' aria-current="page"' : ""}>${name}</a>`).join("")}</nav>
    </div>`;
  }
  const footer = document.querySelector("#site-footer");
  if (footer) {
    footer.className = "site-footer";
    footer.innerHTML = `<div class="wrap"><p>Built by <a href="${OWNER_SITE}">${OWNER_NAME}</a>. Data from CollegeFootballData.com. <a href="${REPO_URL}">Code on GitHub</a>.</p></div>`;
  }
}
document.addEventListener("DOMContentLoaded", renderChrome);

async function loadJSON(name) {
  const res = await fetch(`data/${name}`);
  if (!res.ok) throw new Error(`Couldn't load data/${name}. Make sure it's in site/data/.`);
  return res.json();
}

function showError(selector, err) {
  const el = document.querySelector(selector);
  if (el) el.innerHTML = `<div class="empty">${esc(err.message || err)}</div>`;
  console.error(err);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function pct(p, digits = 0) {
  if (p === null || p === undefined || Number.isNaN(p)) return "–";
  const v = p * 100;
  if (v > 0 && v < 0.5 && digits === 0) return "<1%";
  if (v > 99.5 && v < 100 && digits === 0) return ">99%";
  return `${v.toFixed(digits)}%`;
}

function fmtDate(iso) {
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "America/New_York" });
}

/* ---------- team colors ---------- */

function luminance(hex) {
  const h = (hex || "").replace("#", "");
  if (h.length !== 6) return null;
  const c = [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16) / 255)
    .map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function contrastOnWhite(hex) {
  const l = luminance(hex);
  return l === null ? 0 : 1.05 / (l + 0.05);
}
/** A team's color that stays visible on white: primary, else alternate, else gray. */
function teamColor(team) {
  if (!team) return "#8f8f8c";
  for (const c of [team.color, team.alt_color]) if (c && contrastOnWhite(c) >= 2) return c;
  return "#8f8f8c";
}

/** Team logo; shows a small team-color circle until the image loads, and keeps it if the image fails. */
function logo(team, size = 20) {
  const color = teamColor(team);
  const img = team && team.logo
    ? `<img src="${esc(team.logo)}" alt="" loading="lazy" onload="this.parentNode.classList.add('ok')" onerror="this.remove()">`
    : "";
  return `<span class="logo" style="--c:${color};--s:${size}px" aria-hidden="true">${img}</span>`;
}

/* ---------- tooltip ---------- */

const Tip = (() => {
  let el;
  const make = () => { if (!el) { el = document.createElement("div"); el.className = "tip"; el.setAttribute("role", "tooltip"); document.body.appendChild(el); } return el; };
  function show(html, x, y) {
    const t = make(); t.innerHTML = html; t.classList.add("on");
    let left = x + 14, top = y + 14;
    if (left + t.offsetWidth > innerWidth - 8) left = x - t.offsetWidth - 14;
    if (top + t.offsetHeight > innerHeight - 8) top = y - t.offsetHeight - 14;
    t.style.left = `${Math.max(8, left)}px`; t.style.top = `${Math.max(8, top)}px`;
  }
  const hide = () => el && el.classList.remove("on");
  function attach(node, html) {
    node.addEventListener("pointermove", e => show(html(), e.clientX, e.clientY));
    node.addEventListener("pointerleave", hide);
  }
  return { show, hide, attach };
})();

/* ---------- SVG charts ---------- */

const SVGNS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs = {}, parent) {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}

function niceTicks(lo, hi, count = 5) {
  const span = hi - lo || 1, raw = span / count, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => span / s <= count) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

/** Line chart. series: [{name, color, width?, dash?, values:[{x,y}]}] */
function lineChart(box, series, o = {}) {
  const W = o.width || 520, H = o.height || 280, m = { t: 12, r: 110, b: 30, l: 48 };
  const xs = [...new Set(series.flatMap(s => s.values.map(v => v.x)))].sort((a, b) => a - b);
  const ys = series.flatMap(s => s.values.map(v => v.y));
  let lo = o.yMin ?? Math.min(...ys), hi = Math.max(...ys);
  const pad = (hi - lo) * 0.08 || 0.01;
  if (o.yMin === undefined) lo -= pad;
  hi += pad;
  const X = x => m.l + (xs.indexOf(x) / Math.max(1, xs.length - 1)) * (W - m.l - m.r);
  const Y = y => m.t + (1 - (y - lo) / (hi - lo)) * (H - m.t - m.b);
  const fy = o.yFmt || (v => v);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": o.label || "chart" });

  if (o.shade) {
    const [a, b] = o.shade;
    svgEl("rect", { x: X(a) - 6, y: m.t, width: X(b) - X(a) + 12, height: H - m.t - m.b, fill: "#f6f6f3" }, svg);
    svgEl("text", { x: X(a) - 2, y: m.t + 12, class: "lab" }, svg).textContent = o.shadeLabel || "";
  }
  for (const t of niceTicks(lo, hi, 4)) {
    svgEl("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), stroke: "#e3e3de" }, svg);
    svgEl("text", { x: m.l - 8, y: Y(t) + 4, "text-anchor": "end", class: "lab" }, svg).textContent = fy(t);
  }
  const every = Math.ceil(xs.length / 7);
  xs.forEach((x, i) => { if (i % every === 0) svgEl("text", { x: X(x), y: H - 8, "text-anchor": "middle", class: "lab" }, svg).textContent = x; });

  const ends = [];
  for (const s of series) {
    svgEl("path", { d: s.values.map((v, i) => `${i ? "L" : "M"}${X(v.x)},${Y(v.y)}`).join(""), fill: "none", stroke: s.color,
      "stroke-width": s.width || 2, "stroke-linejoin": "round", ...(s.dash ? { "stroke-dasharray": s.dash } : {}) }, svg);
    const last = s.values[s.values.length - 1];
    if (last) ends.push({ name: s.name, x: X(last.x), y: Y(last.y) });
  }
  ends.sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 15) ends[i].y = ends[i - 1].y + 15;
  if (series.length > 1 || o.endLabel) for (const e of ends) svgEl("text", { x: e.x + 8, y: e.y + 4, class: "dlabel" }, svg).textContent = e.name;

  const cross = svgEl("line", { y1: m.t, y2: H - m.b, stroke: "#5f5f5c", "stroke-dasharray": "3 3", opacity: 0 }, svg);
  const hit = svgEl("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" }, svg);
  hit.addEventListener("pointermove", e => {
    const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * (W / r.width);
    const x = xs.reduce((b, v) => (Math.abs(X(v) - px) < Math.abs(X(b) - px) ? v : b), xs[0]);
    cross.setAttribute("x1", X(x)); cross.setAttribute("x2", X(x)); cross.setAttribute("opacity", 1);
    const rows = series.map(s => ({ s, v: (s.values.find(v => v.x === x) || {}).y })).filter(r => r.v !== undefined);
    Tip.show(`<b>${x}</b><br>` + rows.map(r => `${esc(r.s.name)}: ${fy(r.v)}`).join("<br>"), e.clientX, e.clientY);
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("opacity", 0); Tip.hide(); });

  box.innerHTML = "";
  box.appendChild(svg);
  if (series.length > 1) {
    const lg = document.createElement("div");
    lg.className = "legend";
    lg.innerHTML = series.map(s => `<span><i style="background:${s.dash ? `repeating-linear-gradient(90deg,${s.color} 0 4px,transparent 4px 7px)` : s.color}"></i>${esc(s.name)}</span>`).join("");
    box.appendChild(lg);
  }
}

/** Horizontal bars, one series. rows: [{label, value, color?, tip?}] */
function hbarChart(box, rows, o = {}) {
  const W = o.width || 900, rh = 28, m = { t: 4, r: 60, b: 26, l: o.labelW || 220 };
  const H = m.t + m.b + rows.length * rh;
  const hi = Math.max(...rows.map(r => r.value));
  const X = v => m.l + (v / hi) * (W - m.l - m.r);
  const f = o.fmt || (v => v.toFixed(2));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": o.label || "bar chart" });
  for (const t of niceTicks(0, hi, 4)) {
    svgEl("line", { x1: X(t), x2: X(t), y1: m.t, y2: H - m.b, stroke: "#e3e3de" }, svg);
    svgEl("text", { x: X(t), y: H - 8, "text-anchor": "middle", class: "lab" }, svg).textContent = f(t);
  }
  rows.forEach((r, i) => {
    const y = m.t + i * rh;
    svgEl("text", { x: m.l - 10, y: y + rh / 2 + 4, "text-anchor": "end", class: "dlabel" }, svg).textContent = r.label;
    svgEl("rect", { x: X(0), y: y + 7, width: Math.max(1, X(r.value) - X(0)), height: rh - 14, rx: 2, fill: r.color || "var(--model)" }, svg);
    svgEl("text", { x: X(r.value) + 6, y: y + rh / 2 + 4, class: "lab" }, svg).textContent = f(r.value);
    if (r.tip) Tip.attach(svgEl("rect", { x: 0, y, width: W, height: rh, fill: "transparent" }, svg), () => r.tip);
  });
  box.innerHTML = "";
  box.appendChild(svg);
}

/* Shading for probability cells: 8 steps defined in style.css (--heat-0 … --heat-7). Text stays dark. */
function heat(p) {
  if (!p || p <= 0.005) return "transparent";
  return `var(--heat-${Math.min(7, Math.floor(p * 8))})`;
}
