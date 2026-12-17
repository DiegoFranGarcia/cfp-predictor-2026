"""
inspect_raw.py - Summarize everything fetch.py saved in data/raw/.
Reads local files only; makes no API calls.

Usage (from the repo root):
  python src/inspect_raw.py                  # report for sample season 2025
  python src/inspect_raw.py --season 2024    # use a different sample season
  python src/inspect_raw.py > inspection.txt # save the report to share
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"


def load(dataset: str, season: int):
    f = RAW_DIR / dataset / f"{season}.json"
    if not f.exists():
        return None
    return json.loads(f.read_text())


def flatten(obj, prefix: str = "") -> dict:
    """Flatten nested dicts to dotted keys. Lists are summarized, not expanded."""
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                out.update(flatten(v, key))
            else:
                out[key] = v
    return out


def short(v) -> str:
    if isinstance(v, list):
        return f"list[{len(v)}]"
    s = repr(v)
    return s if len(s) <= 40 else s[:37] + "..."


def section(title: str):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def row_counts():
    section("1. ROW COUNTS BY DATASET AND SEASON")
    datasets = sorted(p.name for p in RAW_DIR.iterdir() if p.is_dir())
    seasons = sorted({int(f.stem.split("_")[0]) for d in datasets
                      for f in (RAW_DIR / d).glob("*.json")})
    if not seasons:
        print("No data files found.")
        return
    header = f"{'dataset':<22}" + "".join(f"{str(s)[2:]:>6}" for s in seasons)
    print(header + "   (column = season, '20' = 2020)")
    for d in datasets:
        if d == "box_scores":
            # one file per week; sum rows per season
            per = Counter()
            for f in (RAW_DIR / d).glob("*.json"):
                per[int(f.stem.split("_")[0])] += len(json.loads(f.read_text()))
            cells = [per.get(s) for s in seasons]
        else:
            cells = []
            for s in seasons:
                data = load(d, s)
                cells.append(None if data is None else (len(data) if isinstance(data, list) else 1))
        print(f"{d:<22}" + "".join(f"{('-' if c is None else c):>6}" for c in cells))


def field_listing(dataset: str, season: int, max_fields: int = 80):
    data = load(dataset, season)
    print(f"\n--- {dataset} ({season}) ---")
    if not data:
        print("  (no data)")
        return
    rec = data[0] if isinstance(data, list) else data
    flat = flatten(rec)
    for i, (k, v) in enumerate(flat.items()):
        if i >= max_fields:
            print(f"  ... {len(flat) - max_fields} more fields")
            break
        print(f"  {k:<45} {short(v)}")
    # show the structure of the first item of any nested list (e.g. lines[])
    for k, v in flat.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            print(f"  [{k}] items have fields:")
            for kk, vv in flatten(v[0]).items():
                print(f"      {kk:<41} {short(vv)}")


def fields(season: int):
    section(f"2. FIELDS IN ONE RECORD PER DATASET (season {season})")
    for d in sorted(p.name for p in RAW_DIR.iterdir() if p.is_dir()):
        if d == "box_scores":
            files = sorted((RAW_DIR / d).glob(f"{season}_*.json"))
            if files:
                data = json.loads(files[0].read_text())
                print(f"\n--- box_scores ({files[0].name}) ---")
                if data:
                    for k, v in flatten(data[0]).items():
                        print(f"  {k:<45} {short(v)}")
            continue
        field_listing(d, season)


def pick(rec: dict, *names):
    for n in names:
        if n in rec:
            return rec[n]
    return None


def checks(season: int):
    section(f"3. QUICK CHECKS (season {season})")

    games = load("games", season) or []
    if games:
        st = Counter(pick(g, "seasonType", "season_type") for g in games)
        done = sum(1 for g in games if pick(g, "completed") or pick(g, "homePoints", "home_points") is not None)
        cls = Counter((pick(g, "homeClassification", "home_division"),
                       pick(g, "awayClassification", "away_division")) for g in games)
        neutral = sum(1 for g in games if pick(g, "neutralSite", "neutral_site"))
        print(f"games: {len(games)} total | by season type: {dict(st)}")
        print(f"  completed/with scores: {done} | neutral site: {neutral}")
        print("  classification pairs (home, away), top 6:")
        for pair, n in cls.most_common(6):
            print(f"    {pair}: {n}")

    lines = load("lines", season) or []
    if lines:
        providers = Counter()
        with_line = 0
        for g in lines:
            ls = g.get("lines") or []
            if any(l.get("spread") is not None for l in ls):
                with_line += 1
            providers.update(l.get("provider") for l in ls)
        has_open = sum(1 for g in lines for l in (g.get("lines") or []) if l.get("spreadOpen") is not None)
        print(f"\nlines: {len(lines)} games | with at least one spread: {with_line}")
        print(f"  providers: {dict(providers.most_common())}")
        print(f"  line entries with an opening spread: {has_open}")

    adv = load("advanced_game_stats", season) or []
    if adv:
        game_ids = {pick(r, "gameId", "game_id") for r in adv}
        per_game = Counter(pick(r, "gameId", "game_id") for r in adv)
        print(f"\nadvanced_game_stats: {len(adv)} team-game rows | {len(game_ids)} games")
        print(f"  rows per game: {dict(Counter(per_game.values()))}  (2 = both teams present)")
        if games:
            fbs_ids = {g["id"] for g in games
                       if pick(g, "homeClassification", "home_division") == "fbs"
                       and pick(g, "awayClassification", "away_division") == "fbs"
                       and (pick(g, "completed") or pick(g, "homePoints", "home_points") is not None)}
            missing = fbs_ids - game_ids
            print(f"  completed FBS-vs-FBS games missing advanced stats: {len(missing)} of {len(fbs_ids)}")

    ranks = load("rankings", season) or []
    if ranks:
        polls = Counter()
        for wk in ranks:
            for p in wk.get("polls", []):
                polls[p.get("poll")] += 1
        print(f"\nrankings: {len(ranks)} poll-weeks | polls seen: {dict(polls)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=2025, help="sample season for fields and checks")
    args = ap.parse_args()
    if not RAW_DIR.exists():
        print("data/raw/ not found. Run src/fetch.py first.")
        return
    row_counts()
    fields(args.season)
    checks(args.season)
    print()


if __name__ == "__main__":
    main()