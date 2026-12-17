/* Ratings page: sortable, filterable table of every FBS team */

const COLS = [
  { key: "rank", label: "Rank" },
  { key: "team", label: "Team", left: true },
  { key: "conference", label: "Conference", left: true },
  { key: "record", label: "Record", sortKey: "wins" },
  { key: "power", label: "Power", fmt: v => v.toFixed(1), bar: true },
  { key: "margin_rating", label: "Scoring", fmt: v => v.toFixed(1) },
  { key: "efficiency", label: "Efficiency", fmt: v => v.toFixed(2) },
  { key: "prior", label: "Preseason", fmt: v => v.toFixed(1) },
];

(async function () {
  let data;
  try { data = await loadJSON(`ratings_${SEASON}.json`); }
  catch (e) { return showError(".table-scroll", e); }

  const teams = data.teams.map(t => ({ ...t, record: `${t.wins}-${t.losses}` }));
  const state = { sort: "rank", dir: 1, q: "", conf: "", cfp: false };
  const confs = [...new Set(teams.map(t => t.conference).filter(Boolean))].sort();
  document.querySelector("#conf").innerHTML += confs.map(c => `<option>${esc(c)}</option>`).join("");

  const maxP = Math.max(...teams.map(t => t.power)), minP = Math.min(...teams.map(t => t.power));
  const table = document.querySelector("#ratings");

  function render() {
    const rows = teams.filter(t =>
      (!state.q || t.team.toLowerCase().includes(state.q)) &&
      (!state.conf || t.conference === state.conf) &&
      (!state.cfp || t.cfp_seed));
    const col = COLS.find(c => c.key === state.sort);
    const k = col.sortKey || col.key;
    rows.sort((a, b) => (typeof a[k] === "string" ? a[k].localeCompare(b[k]) : a[k] - b[k]) * state.dir);

    let h = `<thead><tr>`;
    for (const c of COLS) {
      const sorted = state.sort === c.key ? ` aria-sort="${state.dir === 1 ? "ascending" : "descending"}"` : "";
      h += `<th scope="col" class="${c.left ? "l" : ""}"${sorted}><button type="button" data-k="${c.key}">${c.label}</button></th>`;
    }
    h += `</tr></thead><tbody>`;
    for (const t of rows) {
      const color = teamColor(t);
      h += `<tr>`;
      for (const c of COLS) {
        const v = t[c.key];
        if (c.key === "team") {
          h += `<td class="l"><span class="team-cell">${logo(t)}<b>${esc(v)}</b>${t.cfp_seed ? `<span class="seedtag">No. ${t.cfp_seed} seed</span>` : ""}</span></td>`;
        } else if (c.bar) {
          const zero = (0 - minP) / (maxP - minP) * 100, pos = (v - minP) / (maxP - minP) * 100;
          h += `<td><div class="powercell"><span class="powerbar" aria-hidden="true"><i style="left:${Math.min(zero, pos)}%;width:${Math.max(Math.abs(pos - zero), 1)}%;background:${color}"></i></span><b>${c.fmt(v)}</b></div></td>`;
        } else {
          h += `<td class="${c.left ? "l" : ""}">${v === null || v === undefined ? "–" : c.fmt ? c.fmt(v) : esc(v)}</td>`;
        }
      }
      h += `</tr>`;
    }
    table.innerHTML = h + `</tbody>`;
    document.querySelector("#count").textContent = `${rows.length} of ${teams.length} teams`;
  }

  table.addEventListener("click", e => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    if (state.sort === b.dataset.k) state.dir *= -1;
    else { state.sort = b.dataset.k; state.dir = ["rank", "team", "conference"].includes(b.dataset.k) ? 1 : -1; }
    render();
    table.querySelector(`button[data-k="${state.sort}"]`).focus();
  });
  document.querySelector("#q").addEventListener("input", e => { state.q = e.target.value.trim().toLowerCase(); render(); });
  document.querySelector("#conf").addEventListener("change", e => { state.conf = e.target.value; render(); });
  document.querySelector("#cfp-only").addEventListener("change", e => { state.cfp = e.target.checked; render(); });
  render();
})();
