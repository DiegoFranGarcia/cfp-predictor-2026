/* Method page */

const STAT_NAMES = {
  margin: "Past scoring margin", success_rate: "Success rate", ppa: "EPA per play",
  sd_success_rate: "Success rate, standard downs", sd_ppa: "EPA, standard downs", pass_ppa: "EPA per pass",
  pd_success_rate: "Success rate, passing downs", pd_ppa: "EPA, passing downs", rush_ppa: "EPA per rush",
  line_yards: "Line yards", stuff_rate: "Stuff rate", power_success: "Power success", explosiveness: "Explosiveness",
};
const NAMES = { Combined: "This model", Market: "Vegas", Margin: "Scoring margin only", Elo: "Elo (CFBD)" };
const STYLE = {
  Combined: { color: "var(--model)", width: 3 },
  Market: { color: "var(--vegas)", width: 2 },
  Margin: { color: "var(--minor)", width: 1.5 },
  Elo: { color: "var(--minor)", width: 1.5, dash: "5 4" },
};

(async function () {
  try { renderBacktest(await loadJSON("backtest.json")); } catch (e) { showError("#bt-table", e); }
  try { renderFindings(await loadJSON("eda_findings.json")); } catch (e) { showError("#spread-table", e); }
})();

const find = (rows, model, extra = {}) =>
  rows.find(r => r.model === model && Object.entries(extra).every(([k, v]) => r[k] === v));

function renderBacktest(bt) {
  const C = find(bt.overall, "Combined"), M = find(bt.overall, "Market");
  const E = find(bt.overall, "Elo"), G = find(bt.overall, "Margin");
  const lateC = find(bt.by_bucket, "Combined", { bucket: "late" }), lateM = find(bt.by_bucket, "Market", { bucket: "late" });
  const cfpC = find(bt.by_phase, "Combined", { phase: "CFP" }), cfpM = find(bt.by_phase, "Market", { phase: "CFP" });
  const [y0, y1] = bt.test_seasons;

  // strengths first
  const stat = (big, what) => `<div class="stat"><div class="big">${big}</div><div class="what">${what}</div></div>`;
  let s = stat(pct(C.picks_correct, 1), `of winners picked, ${C.games.toLocaleString("en-US")} games from ${y0} to ${y1}`);
  if (C.brier < E.brier && C.brier < G.brier) s += stat("Beats Elo", "More accurate than CFBD's Elo ratings and a scoring-margin model");
  if (lateC && lateM) s += stat(`${(lateC.mae - lateM.mae).toFixed(2)} pts`, "Behind Vegas's average miss from Week 9 on");
  if (cfpC && cfpM && cfpC.brier <= cfpM.brier) s += stat("CFP edge", `More accurate than Vegas in ${cfpC.games} playoff games (small sample)`);
  document.querySelector("#strengths").innerHTML = s;
  document.querySelector("#bt-sub").textContent = `${y0}–${y1}, using only games played before each prediction`;

  const order = ["Combined", "Market", "Margin", "Elo"];
  let h = `<thead><tr><th class="l" scope="col">Model</th><th scope="col">Picks right</th><th scope="col">Avg. miss (pts)</th><th scope="col">Brier score</th></tr></thead><tbody>`;
  for (const n of order) {
    const r = find(bt.overall, n);
    h += `<tr><th class="l" scope="row">${NAMES[n]}</th><td>${pct(r.picks_correct, 1)}</td><td>${r.mae.toFixed(2)}</td><td>${r.brier.toFixed(3)}</td></tr>`;
  }
  document.querySelector("#bt-table").innerHTML = h + "</tbody>";

  lineChart(document.querySelector("#bt-chart"), order.map(n => ({
    name: NAMES[n], ...STYLE[n], values: bt.by_season.filter(r => r.model === n).map(r => ({ x: r.season, y: r.brier })),
  })), { yFmt: v => v.toFixed(3), shade: [y0, y1], shadeLabel: "Test seasons", label: "Brier score by season" });

  calibChart(document.querySelector("#calib-chart"), bt.calibration_combined);

  const buckets = [["early", "Weeks 1–3"], ["mid", "Weeks 4–8"], ["late", "Week 9 on"], ["post", "Bowls and playoff"]];
  let b = `<thead><tr><th class="l" scope="col">Part of season</th><th scope="col">This model</th><th scope="col">Vegas</th></tr></thead><tbody>`;
  for (const [k, lab] of buckets) {
    const c = find(bt.by_bucket, "Combined", { bucket: k }), m = find(bt.by_bucket, "Market", { bucket: k });
    if (c && m) b += `<tr><td class="l">${lab}</td><td>${c.mae.toFixed(2)}</td><td>${m.mae.toFixed(2)}</td></tr>`;
  }
  document.querySelector("#bucket-table").innerHTML = b + "</tbody>";
  document.querySelector("#vegas-text").textContent =
    `Vegas is sharper overall (Brier ${M.brier.toFixed(3)} vs. ${C.brier.toFixed(3)}), mostly in September and bowl season, when roster news matters most. By late season the gap nearly closes.`;
}

function calibChart(box, bins) {
  const S = 340, m = { t: 10, r: 12, b: 40, l: 46 };
  const X = p => m.l + p * (S - m.l - m.r), Y = p => S - m.b - p * (S - m.t - m.b);
  const svg = svgEl("svg", { viewBox: `0 0 ${S} ${S}`, role: "img", "aria-label": "Calibration chart" });
  for (const t of [0, 0.25, 0.5, 0.75, 1]) {
    svgEl("line", { x1: X(t), x2: X(t), y1: m.t, y2: S - m.b, stroke: "#e3e3de" }, svg);
    svgEl("line", { x1: m.l, x2: S - m.r, y1: Y(t), y2: Y(t), stroke: "#e3e3de" }, svg);
    svgEl("text", { x: X(t), y: S - m.b + 16, "text-anchor": "middle", class: "lab" }, svg).textContent = `${t * 100}%`;
    svgEl("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end", class: "lab" }, svg).textContent = `${t * 100}%`;
  }
  svgEl("line", { x1: X(0), y1: Y(0), x2: X(1), y2: Y(1), stroke: "#111", "stroke-dasharray": "4 4", opacity: 0.5 }, svg);
  svgEl("text", { x: X(0.5), y: S - 4, "text-anchor": "middle", class: "lab" }, svg).textContent = "Predicted";
  const nMax = Math.max(...bins.map(b => b.n));
  for (const b of bins) {
    svgEl("circle", { cx: X(b.predicted), cy: Y(b.actual), r: 4 + 6 * Math.sqrt(b.n / nMax), fill: "var(--model)", stroke: "#fff", "stroke-width": 2 }, svg);
    Tip.attach(svgEl("circle", { cx: X(b.predicted), cy: Y(b.actual), r: 16, fill: "transparent" }, svg),
      () => `Predicted ${pct(b.predicted)}<br>Won ${pct(b.actual)}<br>${b.n.toLocaleString("en-US")} games`);
  }
  box.innerHTML = "";
  box.appendChild(svg);
}

function renderFindings(f) {
  document.querySelector("#spread-text").textContent = `Results land about ${f.sigma_error.toFixed(1)} points from the spread in a typical game.`;
  let t = `<thead><tr><th class="l" scope="col">Favored by</th><th scope="col">Wins</th></tr></thead><tbody>`;
  for (const [pts, p] of f.spread_to_winprob || []) t += `<tr><td class="l">${pts} pt${pts === 1 ? "" : "s"}</td><td>${pct(p)}</td></tr>`;
  document.querySelector("#spread-table").innerHTML = t + "</tbody>";

  const hfa = Object.entries(f.hfa_by_season || {}).map(([s, v]) => ({ x: +s, y: v }));
  const recent = hfa.filter(r => r.x >= 2024);
  const recentAvg = recent.length ? recent.reduce((a, r) => a + r.y, 0) / recent.length : null;
  document.querySelector("#hfa-text").textContent =
    `Worth ${f.hfa_mean.toFixed(1)} points on average${recentAvg ? `, about ${recentAvg.toFixed(1)} since 2024` : ""}. It nearly vanished in 2020's empty stadiums.`;
  lineChart(document.querySelector("#hfa-chart"), [{ name: "Home field", color: "var(--model)", width: 2.5, values: hfa }],
    { height: 230, yMin: 0, yFmt: v => v.toFixed(1), label: "Home-field advantage in points by season" });

  const ps = (f.predictive_stats || []).slice().sort((a, b) => Math.abs(b.predicts) - Math.abs(a.predicts));
  const expl = ps.find(r => r.stat === "explosiveness");
  document.querySelector("#pred-text").textContent =
    `How well each stat from the first half of a season predicts scoring margin in the second half. Gray is past scoring margin, the baseline.` +
    (expl ? ` Explosiveness barely predicts anything, so the model leaves it out.` : "");
  hbarChart(document.querySelector("#pred-chart"), ps.map(r => ({
    label: STAT_NAMES[r.stat] || r.stat, value: Math.abs(r.predicts), color: r.stat === "margin" ? "var(--minor)" : "var(--model)",
    tip: `<b>${esc(STAT_NAMES[r.stat] || r.stat)}</b><br>Correlation: ${r.predicts.toFixed(2)}`,
  })), { label: "How well each stat predicts future scoring margin" });

  document.querySelector("#bye-text").textContent =
    `A regular-season bye is worth about ${f.bye_effect_pts.toFixed(1)} points, and Vegas already prices it in. Playoff byes are the open question: teams coming off one went 1–7 in the 2024 and 2025 quarterfinals.`;
}
