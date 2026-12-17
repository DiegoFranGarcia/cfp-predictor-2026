# CFP Predictor 2026

A data-driven forecast of the College Football Playoff: team ratings built from
opponent-adjusted efficiency, a point-margin model checked against the betting
market, and a Monte Carlo simulation of the bracket. Results are published as a
static site on GitHub Pages.

## Project layout

```
cfp-predictor-2026/
├── config/bracket_2026.json   # seeds, matchups, results so far
├── adjustments.csv            # manual injury / opt-out adjustments (points)
├── data/
│   ├── raw/                   # untouched API responses (git-ignored)
│   └── processed/             # cleaned tables (git-ignored)
├── notebooks/                 # analysis, ratings, backtests
├── predictions/               # dated prediction snapshots; never edited
├── site/                      # the static site (HTML/CSS/JS + site/data/*.json)
├── src/
│   └── fetch.py               # polite, cached CFBD data pull
└── .github/workflows/deploy.yml
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then paste your key into .env
```

Get a free key at <https://collegefootballdata.com/key>. The free tier allows
1,000 calls a month; the full default pull needs about 140.

## Pulling data

Always dry-run first. It shows exactly which calls would be made and costs nothing:

```bash
python src/fetch.py --dry-run
python src/fetch.py
```

How the script keeps call use low:

- Every response is saved to `data/raw/<dataset>/<season>.json`. Cached files are
  never fetched again, so re-running is free and an interrupted run resumes where it stopped.
- Finished seasons are frozen. The current season is only re-pulled with `--refresh-current`.
- It checks your remaining monthly quota first and refuses to start if the plan
  wouldn't leave a reserve (default 50 calls).
- Calls are spaced 1.5 s apart, with backoff on rate limits and server errors.
- Every call is logged to `data/raw/_call_log.csv`.

Useful options:

| Command | What it does |
|---|---|
| `--only games lines` | Pull only some datasets |
| `--start 2018 --end 2020` | Limit the seasons |
| `--refresh-current` | Re-pull the current season (e.g. after a round is played) |
| `--box-scores` | Also pull per-week box scores (~18 calls per season; optional) |
| `--delay 3` | Space calls further apart |

### Datasets

| Folder | Contents | Use |
|---|---|---|
| `games` | Every game, scores, site, week | Core results |
| `advanced_game_stats` | Per-game EPA, success rate, explosiveness, havoc (garbage time removed) | Main model inputs |
| `lines` | Spreads, totals, moneylines from several books | Market benchmark |
| `talent`, `returning_production` | Roster talent and returning production | Preseason priors |
| `fbs_teams`, `calendar`, `rankings` | Membership, week dates, polls and CFP rankings | Joins and the Ratings page |
| `sp_ratings`, `fpi_ratings`, `srs_ratings` | End-of-season published ratings | **Comparison only** |

The published ratings are end-of-season numbers that already include the games
you'd be predicting. Never use them as model inputs in a backtest; they're only
for checking how your ratings line up with established ones.

## The site

`site/` is a static site (plain HTML, CSS and JavaScript) published to GitHub Pages by
`.github/workflows/deploy.yml`. It is a frozen snapshot of the pre-playoff forecast:
nothing needs updating after it's published.

Pages: Forecast (bracket, title odds, first-round lines, odds by round, about),
Ratings (every FBS team), Method (how it works and the backtest).

It reads four files in `site/data/`:

| File | Written by |
|---|---|
| `bracket_2026.json` | notebook 03 |
| `eda_findings.json` | notebook 01 |
| `ratings_2026.json`, `backtest.json` | `python src/export_site.py` |

Preview locally (the pages load data with `fetch`, so opening the HTML file directly won't work):

```bash
python -m http.server 8000 -d site
# then open http://localhost:8000
```

## Data source

All data comes from [CollegeFootballData.com](https://collegefootballdata.com).
Raw data is kept out of the repo; the site publishes only derived results.