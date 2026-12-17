"""
build_tables.py - Turn the raw CFBD JSON in data/raw/ into clean tables.
Reads local files only; makes no API calls.

Outputs (data/processed/):
  games.parquet        one row per game involving at least one FBS team
  team_games.parquet   two rows per game (one from each team's side) with
                       that team's offensive and defensive efficiency
  team_seasons.parquet one row per FBS team per season: conference, stadium
                       location, talent, returning production, and the
                       published end-of-season ratings (cmp_* columns,
                       comparison only)

Usage (from the repo root):
  python src/build_tables.py
  python src/build_tables.py > build_report.txt   # save the checks to share
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed"

CFP_NOTE = re.compile(r"college football playoff|\bcfp\b", re.IGNORECASE)

# Advanced-stat fields kept per side (offense/defense) -> short column suffix.
# Season totals (totalPPA, lineYardsTotal, ...) are dropped: per-play x plays.
ADV_FIELDS = {
    "plays": "plays",
    "drives": "drives",
    "ppa": "ppa",
    "successRate": "success_rate",
    "explosiveness": "explosiveness",
    "powerSuccess": "power_success",
    "stuffRate": "stuff_rate",
    "lineYards": "line_yards",
    "secondLevelYards": "second_level_yards",
    "openFieldYards": "open_field_yards",
    "standardDowns.ppa": "sd_ppa",
    "standardDowns.successRate": "sd_success_rate",
    "standardDowns.explosiveness": "sd_explosiveness",
    "passingDowns.ppa": "pd_ppa",
    "passingDowns.successRate": "pd_success_rate",
    "passingDowns.explosiveness": "pd_explosiveness",
    "rushingPlays.ppa": "rush_ppa",
    "rushingPlays.successRate": "rush_success_rate",
    "rushingPlays.explosiveness": "rush_explosiveness",
    "passingPlays.ppa": "pass_ppa",
    "passingPlays.successRate": "pass_success_rate",
    "passingPlays.explosiveness": "pass_explosiveness",
}


# ---------------------------------------------------------------------------
# Loading helpers
# ---------------------------------------------------------------------------

def load_all(dataset: str) -> list[dict]:
    """All records of a dataset across seasons. Adds _file_season to each."""
    rows = []
    folder = RAW / dataset
    if not folder.exists():
        print(f"  ! {dataset}: folder not found, skipping")
        return rows
    for f in sorted(folder.glob("*.json")):
        season = int(f.stem.split("_")[0])
        data = json.loads(f.read_text())
        if isinstance(data, list):
            for r in data:
                if isinstance(r, dict):
                    r["_file_season"] = season
                    rows.append(r)
    return rows


def dig(d: dict, dotted: str):
    """Get a nested value by dotted path, or None."""
    cur = d
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def num(x):
    """Coerce to float; None/blank/garbage -> NaN."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def ml_to_prob(ml) -> float:
    """American moneyline -> implied probability (with vig)."""
    ml = num(ml)
    if np.isnan(ml) or ml == 0:
        return np.nan
    return -ml / (-ml + 100) if ml < 0 else 100 / (ml + 100)


# ---------------------------------------------------------------------------
# Games
# ---------------------------------------------------------------------------

def build_games() -> pd.DataFrame:
    raw = load_all("games")
    recs = []
    for g in raw:
        st = g.get("seasonType")
        if st not in ("regular", "postseason"):
            continue
        hc, ac = g.get("homeClassification"), g.get("awayClassification")
        if "fbs" not in (hc, ac):
            continue
        other = ac if hc == "fbs" else hc
        if hc == "fbs" and ac == "fbs":
            matchup = "fbs_vs_fbs"
        elif other == "fcs":
            matchup = "fbs_vs_fcs"
        else:
            matchup = "fbs_vs_other"

        notes = g.get("notes") or ""
        playoff = g.get("playoff")
        cfp = bool(playoff) or bool(CFP_NOTE.search(notes))

        hp, ap = num(g.get("homePoints")), num(g.get("awayPoints"))
        completed = bool(g.get("completed")) and not (np.isnan(hp) or np.isnan(ap))

        recs.append({
            "game_id": g.get("id"),
            "season": g.get("season", g["_file_season"]),
            "week": g.get("week"),
            "season_type": st,
            "start_date": g.get("startDate"),
            "completed": completed,
            "neutral_site": bool(g.get("neutralSite")),
            "conference_game": bool(g.get("conferenceGame")),
            "venue_id": g.get("venueId"),
            "venue": g.get("venue"),
            "notes": notes or None,
            "cfp_game": cfp,
            "matchup": matchup,
            "home_team": g.get("homeTeam"),
            "home_id": g.get("homeId"),
            "home_conference": g.get("homeConference"),
            "home_classification": hc,
            "home_points": hp if completed else np.nan,
            "home_pregame_elo": num(g.get("homePregameElo")),
            "away_team": g.get("awayTeam"),
            "away_id": g.get("awayId"),
            "away_conference": g.get("awayConference"),
            "away_classification": ac,
            "away_points": ap if completed else np.nan,
            "away_pregame_elo": num(g.get("awayPregameElo")),
            # Postgame fields (PostgameWinProbability, PostgameElo,
            # excitementIndex) are deliberately dropped: they leak the result.
        })

    games = pd.DataFrame(recs)
    games["start_date"] = pd.to_datetime(games["start_date"], utc=True, errors="coerce")
    games["margin"] = games["home_points"] - games["away_points"]
    games["home_win"] = np.where(games["completed"], (games["margin"] > 0).astype(float), np.nan)
    games.loc[games["completed"] & (games["margin"] == 0), "home_win"] = 0.5  # pre-OT era safety
    return games


# ---------------------------------------------------------------------------
# Betting lines
# ---------------------------------------------------------------------------

def build_lines() -> pd.DataFrame:
    raw = load_all("lines")
    recs = []
    for g in raw:
        books = g.get("lines") or []
        spreads, opens, totals, probs, providers = [], [], [], [], []
        for b in books:
            s = num(b.get("spread"))
            if not np.isnan(s):
                spreads.append(s)
                providers.append(b.get("provider") or "unknown")
            o = num(b.get("spreadOpen"))
            if not np.isnan(o):
                opens.append(o)
            t = num(b.get("overUnder"))
            if not np.isnan(t):
                totals.append(t)
            ph, pa = ml_to_prob(b.get("homeMoneyline")), ml_to_prob(b.get("awayMoneyline"))
            if not (np.isnan(ph) or np.isnan(pa)) and ph + pa > 0:
                probs.append(ph / (ph + pa))          # remove the vig
        recs.append({
            "game_id": g.get("id"),
            "spread": np.median(spreads) if spreads else np.nan,
            "spread_open": np.median(opens) if opens else np.nan,
            "total": np.median(totals) if totals else np.nan,
            "market_home_win_prob": np.median(probs) if probs else np.nan,
            "n_books": len(spreads),
            "spread_range": (max(spreads) - min(spreads)) if spreads else np.nan,
            "books": ",".join(sorted(set(providers))) if providers else None,
        })
    lines = pd.DataFrame(recs).drop_duplicates("game_id")
    # CFBD spreads are from the home team's side: home -7 means home favored by 7.
    lines["market_home_margin"] = -lines["spread"]
    lines["market_home_margin_open"] = -lines["spread_open"]
    return lines


# ---------------------------------------------------------------------------
# Team-game table
# ---------------------------------------------------------------------------

def build_advanced() -> pd.DataFrame:
    raw = load_all("advanced_game_stats")
    recs = []
    for r in raw:
        row = {"game_id": r.get("gameId"), "team": r.get("team")}
        for side, prefix in (("offense", "off"), ("defense", "def")):
            for field, short in ADV_FIELDS.items():
                row[f"{prefix}_{short}"] = num(dig(r, f"{side}.{field}"))
        recs.append(row)
    adv = pd.DataFrame(recs)
    return adv.drop_duplicates(["game_id", "team"])


def build_team_games(games: pd.DataFrame, adv: pd.DataFrame) -> pd.DataFrame:
    common = ["game_id", "season", "week", "season_type", "start_date", "completed",
              "neutral_site", "conference_game", "cfp_game", "matchup"]

    def side(us: str, them: str, sign: int) -> pd.DataFrame:
        df = games[common].copy()
        df["team"] = games[f"{us}_team"]
        df["team_id"] = games[f"{us}_id"]
        df["conference"] = games[f"{us}_conference"]
        df["classification"] = games[f"{us}_classification"]
        df["opponent"] = games[f"{them}_team"]
        df["opponent_id"] = games[f"{them}_id"]
        df["opponent_conference"] = games[f"{them}_conference"]
        df["opponent_classification"] = games[f"{them}_classification"]
        df["location"] = np.where(games["neutral_site"], "neutral", us)
        df["points_for"] = games[f"{us}_points"]
        df["points_against"] = games[f"{them}_points"]
        df["margin"] = df["points_for"] - df["points_against"]
        df["pregame_elo"] = games[f"{us}_pregame_elo"]
        df["opp_pregame_elo"] = games[f"{them}_pregame_elo"]
        df["market_margin"] = sign * games["market_home_margin"]
        df["market_win_prob"] = (games["market_home_win_prob"] if sign == 1
                                 else 1 - games["market_home_win_prob"])
        return df

    tg = pd.concat([side("home", "away", 1), side("away", "home", -1)], ignore_index=True)
    tg = tg.merge(adv, on=["game_id", "team"], how="left")
    return tg.sort_values(["season", "start_date", "game_id", "location"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Team-season table
# ---------------------------------------------------------------------------

def build_team_seasons() -> pd.DataFrame:
    teams = pd.DataFrame([{
        "season": t["_file_season"],
        "team": t.get("school"),
        "team_id": t.get("id"),
        "conference": t.get("conference"),
        "abbreviation": t.get("abbreviation"),
        "color": t.get("color"),
        "alt_color": t.get("alternateColor"),
        "logo": (t.get("logos") or [None])[0],
        "stadium": dig(t, "location.name"),
        "city": dig(t, "location.city"),
        "state": dig(t, "location.state"),
        "latitude": num(dig(t, "location.latitude")),
        "longitude": num(dig(t, "location.longitude")),
        "elevation_m": num(dig(t, "location.elevation")),
        "timezone": dig(t, "location.timezone"),
        "dome": dig(t, "location.dome"),
    } for t in load_all("fbs_teams")])

    def simple(dataset, cols, season_key="_file_season"):
        rows = load_all(dataset)
        if not rows:
            return pd.DataFrame(columns=["season", "team"] + list(cols.values()))
        df = pd.DataFrame([{"season": r[season_key], "team": r.get("team"),
                            **{new: num(dig(r, old)) for old, new in cols.items()}} for r in rows])
        return df.drop_duplicates(["season", "team"])

    talent = simple("talent", {"talent": "talent"})
    ret = simple("returning_production", {
        "percentPPA": "ret_ppa_pct", "percentPassingPPA": "ret_pass_ppa_pct",
        "percentRushingPPA": "ret_rush_ppa_pct", "percentReceivingPPA": "ret_recv_ppa_pct",
        "usage": "ret_usage"})
    sp = simple("sp_ratings", {"rating": "cmp_sp", "offense.rating": "cmp_sp_off",
                               "defense.rating": "cmp_sp_def"})
    fpi = simple("fpi_ratings", {"fpi": "cmp_fpi"})
    srs = simple("srs_ratings", {"rating": "cmp_srs"})

    ts = teams
    for df in (talent, ret, sp, fpi, srs):
        ts = ts.merge(df, on=["season", "team"], how="left")
    return ts.sort_values(["season", "team"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def report(games: pd.DataFrame, tg: pd.DataFrame, ts: pd.DataFrame):
    print("\n" + "=" * 78)
    print("CHECKS BY SEASON  (spread/adv columns: share of completed FBS-vs-FBS games)")
    print("=" * 78)
    print(f"{'season':>6} {'games':>6} {'fbs-fbs':>8} {'fbs-fcs':>8} {'other':>6} "
          f"{'done':>6} {'cfp':>4} {'spread':>7} {'adv':>6} {'mkt~margin r':>13}")
    for s, g in games.groupby("season"):
        ff = g[(g["matchup"] == "fbs_vs_fbs") & g["completed"]]
        ids = set(ff["game_id"])
        adv_ok = tg[tg["game_id"].isin(ids)].groupby("game_id")["off_ppa"].apply(
            lambda x: x.notna().all())
        has_spread = ff["spread"].notna()
        r = ff.loc[has_spread, ["market_home_margin", "margin"]].corr().iloc[0, 1] \
            if has_spread.sum() > 10 else np.nan
        print(f"{s:>6} {len(g):>6} {len(ff):>8} {(g['matchup'] == 'fbs_vs_fcs').sum():>8} "
              f"{(g['matchup'] == 'fbs_vs_other').sum():>6} {g['completed'].sum():>6} "
              f"{g['cfp_game'].sum():>4} {has_spread.mean() if len(ff) else np.nan:>7.1%} "
              f"{adv_ok.mean() if len(adv_ok) else np.nan:>6.1%} {r:>13.3f}")
    print("\n  'mkt~margin r' = correlation of market predicted margin with actual margin.")
    print("  Expect roughly +0.6 to +0.8. A negative value would mean the spread sign is flipped.")

    print("\nSPORTSBOOKS FOUND, BY SEASON (games with a spread from that book)")
    books = games.dropna(subset=["books"])[["season", "books"]].copy()
    books["book"] = books["books"].str.split(",")
    books = books.explode("book")
    pivot = books.groupby(["season", "book"]).size().unstack(fill_value=0)
    print(pivot.to_string())

    ff_done = games[(games["matchup"] == "fbs_vs_fbs") & games["completed"]]
    print("\nMARKET ACCURACY ON COMPLETED FBS-vs-FBS GAMES (all seasons)")
    m = ff_done.dropna(subset=["market_home_margin"])
    err = m["margin"] - m["market_home_margin"]
    print(f"  games with a spread: {len(m):,}")
    print(f"  mean error (actual - market): {err.mean():+.2f} pts   (near 0 = unbiased)")
    print(f"  std of error: {err.std():.2f} pts   (the noise level a model has to live with)")
    print(f"  mean absolute error: {err.abs().mean():.2f} pts")
    hw = m.dropna(subset=["market_home_win_prob"])
    if len(hw):
        brier = ((hw["market_home_win_prob"] - hw["home_win"]) ** 2).mean()
        print(f"  moneyline win-prob Brier score: {brier:.4f} on {len(hw):,} games  (the bar to beat)")

    print("\nCFP GAMES FOUND (check against the real brackets)")
    cfp = games[games["cfp_game"]].sort_values("start_date")
    for s, g in cfp.groupby("season"):
        print(f"  {s}: {len(g)} games")
        for _, row in g.iterrows():
            score = (f"{row['home_points']:.0f}-{row['away_points']:.0f}"
                     if row["completed"] else "not played")
            print(f"     {str(row['start_date'])[:10]}  {row['home_team']} vs {row['away_team']}  "
                  f"{score}  | {row['notes']}")

    print("\nINTEGRITY")
    print(f"  duplicate game_ids in games: {games['game_id'].duplicated().sum()}")
    per = tg.groupby("game_id").size()
    print(f"  team_games rows per game: {per.value_counts().to_dict()}  (expect {{2: n}})")
    adv_rows = tg["off_ppa"].notna().sum()
    print(f"  team_games rows with advanced stats: {adv_rows:,} of {len(tg):,}")
    upcoming = games[~games["completed"]]
    print(f"  upcoming (not completed) games: {len(upcoming)} "
          f"{ {int(k): int(v) for k, v in upcoming.groupby('season').size().items()} if len(upcoming) else ''}")
    gap = ts.groupby("season")[["talent", "ret_ppa_pct", "cmp_sp", "cmp_fpi", "cmp_srs"]].apply(
        lambda d: d.isna().sum())
    print("\n  team_seasons: FBS teams with NO value, by season")
    print("  " + gap.to_string().replace("\n", "\n  "))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print("Building games...")
    games = build_games()
    print("Building lines...")
    lines = build_lines()
    games = games.merge(lines, on="game_id", how="left")
    games["n_books"] = games["n_books"].fillna(0).astype(int)
    print("Building team_games...")
    adv = build_advanced()
    tg = build_team_games(games, adv)
    print("Building team_seasons...")
    ts = build_team_seasons()

    games = games.sort_values(["season", "start_date", "game_id"]).reset_index(drop=True)
    games.to_parquet(OUT / "games.parquet", index=False)
    tg.to_parquet(OUT / "team_games.parquet", index=False)
    ts.to_parquet(OUT / "team_seasons.parquet", index=False)
    print(f"\nSaved to {OUT.relative_to(ROOT)}/")
    print(f"  games.parquet        {len(games):>7,} rows x {games.shape[1]} cols")
    print(f"  team_games.parquet   {len(tg):>7,} rows x {tg.shape[1]} cols")
    print(f"  team_seasons.parquet {len(ts):>7,} rows x {ts.shape[1]} cols")

    report(games, tg, ts)


if __name__ == "__main__":
    main()