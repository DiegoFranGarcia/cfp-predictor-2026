/* Forecast (home) page */

const REACH_KEY = { "Quarterfinals": "Quarterfinals", "Semifinals": "Semifinals", "National Championship": "Final" };

let INFO = {};   // team name -> ratings row (color, logo)

(async function () {
  let data, ratings;
  try {
    [data, ratings] = await Promise.all([loadJSON(`bracket_${SEASON}.json`), loadJSON(`ratings_${SEASON}.json`)]);
  } catch (e) {
    return showError("#bracket", e);
  }
  const teamInfo = Object.fromEntries(ratings.teams.map(t => [t.team, t]));
  INFO = teamInfo;
  const adv = data.advancement;
  const seedOf = Object.fromEntries(Object.entries(adv).map(([t, v]) => [t, v.seed]));

  document.querySelector("#lede").textContent =
    `Made ${fmtDate(data.created_utc)}, before the first round, from ${data.settings.n_sims.toLocaleString("en-US")} simulated brackets.`;

  renderBracket(data.bracket, adv, seedOf);
  renderOdds(adv, seedOf, teamInfo);
  renderMatchups(data.games.filter(g => g.round === "First Round"), seedOf);
  renderTable(adv);
})();

const byOdds = (obj, key = "Champion") =>
  Object.entries(obj).map(([team, v]) => ({ team, ...(typeof v === "number" ? { [key]: v } : v) })).sort((a, b) => b[key] - a[key]);

/* ---------- bracket ---------- */

function renderBracket(bracket, adv, seedOf) {
  const seeds = bracket.seeds;
  const games = {};
  bracket.rounds.forEach((r, ri) => r.games.forEach(g => { games[g.id] = { ...g, round: r.name, ri }; }));
  const refsOf = g => ("home" in g ? [g.home, g.away] : g.teams);
  const teamsFrom = ref => {
    const [kind, val] = ref.split(":");
    return kind === "seed" ? [seeds[val]] : refsOf(games[val]).flatMap(teamsFrom);
  };

  // top-to-bottom order in each round: walk from the final, left to right
  const order = bracket.rounds.map(() => []);
  (function walk(id) {
    const g = games[id];
    order[g.ri].push(id);
    for (const ref of refsOf(g)) { const [k, v] = ref.split(":"); if (k === "winner") walk(v); }
  })(bracket.rounds[bracket.rounds.length - 1].games[0].id);

  // first listed team in bold, the rest smaller; the champion box lists everyone at full size
  const list = (cands, show, allMajor = false) => {
    let h = cands.slice(0, show).map((c, i) =>
      `<div class="cand${i > 0 && !allMajor ? " minor" : ""}"><span class="s">${seedOf[c.team]}</span><span class="team-cell">${logo(INFO[c.team], i > 0 && !allMajor ? 14 : 16)}${esc(c.team)}</span><span class="p">${pct(c.p)}</span></div>`).join("");
    const rest = cands.length - show;
    if (rest > 0) h += `<div class="more">+${rest} more</div>`;
    return h;
  };

  let html = "";
  bracket.rounds.forEach((r, ri) => {
    const title = r.name === "National Championship" ? "Championship" : r.name;
    html += `<div class="round-col"><div class="round-title">${title}</div><div class="round">`;
    for (const id of order[ri]) {
      const g = games[id];
      const key = REACH_KEY[g.round];
      const sides = refsOf(g).map(ref => {
        const [kind, val] = ref.split(":");
        if (!key) return list([{ team: seeds[val], p: adv[seeds[val]].Quarterfinals }], 1);
        const cands = (kind === "seed" ? [seeds[val]] : teamsFrom(ref))
          .map(t => ({ team: t, p: adv[t][key] })).filter(c => c.p > 0).sort((a, b) => b.p - a.p);
        return list(cands, 2);
      });
      const meta = "home" in g ? `At ${esc(seeds[g.home.split(":")[1]])}` : esc(g.bowl || "");
      html += `<div class="game">${meta ? `<div class="meta">${meta}</div>` : ""}${sides.map(s => `<div class="side">${s}</div>`).join("")}</div>`;
    }
    html += `</div></div>`;
  });
  const champs = byOdds(adv).filter(t => t.Champion > 0).map(t => ({ team: t.team, p: t.Champion }));
  html += `<div class="round-col"><div class="round-title">Champion</div><div class="round"><div class="game champ"><div class="meta">Wins it all</div>${list(champs, 4, true)}</div></div></div>`;
  document.querySelector("#bracket").innerHTML = html;
}

/* ---------- title odds ---------- */

function renderOdds(adv, seedOf, teamInfo) {
  const box = document.querySelector("#odds");
  const odds = Object.fromEntries(Object.entries(adv).map(([t, v]) => [t, v.Champion]));
  const rows = Object.entries(odds).map(([team, p]) => ({ team, p })).sort((a, b) => b.p - a.p);
  const scaleMax = Math.max(40, Math.ceil(Math.max(...rows.map(r => r.p)) * 10 + 0.4) * 10);
  const fmt = p => pct(p, p > 0 && p < 0.1 ? 1 : 0);

  let h = `<div class="odds-scale" aria-hidden="true">`;
  for (let v = 10; v <= scaleMax; v += 10) h += `<span style="left:${(v / scaleMax) * 100}%">${v}%</span>`;
  h += `</div><div class="odds-rows" role="list"><div class="odds-grid" aria-hidden="true">`;
  for (let v = 10; v <= scaleMax; v += 10) h += `<i style="left:${(v / scaleMax) * 100}%"></i>`;
  h += `</div>`;
  for (const r of rows) {
    const color = teamColor(teamInfo[r.team]);
    h += `<div class="odds-row" role="listitem" data-team="${esc(r.team)}">
      <div class="who"><span class="seed">${seedOf[r.team]}</span>${logo(teamInfo[r.team], 22)}${esc(r.team)}</div>
      <div class="track"><div class="bar" style="width:${(r.p * 100 / scaleMax) * 100}%;background:${color}"></div></div>
      <div class="val">${fmt(r.p)}</div></div>`;
  }
  box.innerHTML = h + `</div>`;
  box.querySelectorAll(".odds-row").forEach(n => {
    const a = adv[n.dataset.team];
    Tip.attach(n, () => `<b>${esc(n.dataset.team)}</b><br>Semifinals: ${pct(a.Semifinals)}<br>Title game: ${pct(a.Final)}<br>Champion: ${pct(a.Champion, 1)}`);
  });
}

/* ---------- first-round matchups ---------- */

function renderMatchups(games, seedOf) {
  const line = (a, b, m, p) => {
    if (m === null || m === undefined) return "No line";
    const fav = m >= 0 ? a : b;
    return `${esc(fav)} by ${Math.abs(m).toFixed(1)} (${pct(Math.max(p, 1 - p))})`;
  };
  document.querySelector("#matchups").innerHTML = games.map(g => `
    <article class="matchup">
      <h3><span class="mt"><span class="s">${seedOf[g.team_a]}</span>${logo(INFO[g.team_a], 22)}${esc(g.team_a)}</span>
          <span class="mt"><span class="s">${seedOf[g.team_b]}</span>${logo(INFO[g.team_b], 22)}${esc(g.team_b)}</span></h3>
      <dl><dt>Model</dt><dd>${line(g.team_a, g.team_b, g.model_margin_a, g.model_win_a)}</dd>
          <dt>Vegas</dt><dd>${line(g.team_a, g.team_b, g.market_margin_a, g.market_win_a)}</dd></dl>
    </article>`).join("");
}

/* ---------- odds by round ---------- */

function renderTable(adv) {
  const cols = [["Quarterfinals", "Quarterfinals"], ["Semifinals", "Semifinals"], ["Final", "Title game"], ["Champion", "Champion"]];
  let h = `<thead><tr><th class="l" scope="col">Team</th><th scope="col">Seed</th>${cols.map(c => `<th scope="col">${c[1]}</th>`).join("")}</tr></thead><tbody>`;
  for (const r of byOdds(adv)) {
    h += `<tr><th class="l" scope="row"><span class="team-cell">${logo(INFO[r.team])}${esc(r.team)}</span></th><td>${r.seed}</td>` +
      cols.map(([k]) => `<td class="h" style="background:${heat(r[k])}">${pct(r[k], k === "Champion" && r[k] > 0 && r[k] < 0.1 ? 1 : 0)}</td>`).join("") + `</tr>`;
  }
  document.querySelector("#adv").innerHTML = h + "</tbody>";
}
