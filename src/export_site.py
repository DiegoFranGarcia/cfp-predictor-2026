"""
export_site.py - Write the JSON files the static site reads into site/data/.
Reads local files only; makes no API calls.

Run once after notebook 03:
  python src/export_site.py

Writes:
  site/data/ratings_<season>.json every FBS team: power rating, components, record, seed, team colors, logo
  site/data/backtest.json       test-season results, Brier by season, calibration, by part of season

Already written by notebooks (left as is):
  site/data/bracket_<season>.json  (notebook 03)
  site/data/eda_findings.json      (notebook 01)
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data" / "processed"
SITE = ROOT / "site" / "data"
SEASON = 2026

TEST = list(range(2020, SEASON))
MODELS = {"Elo": "pred_elo", "Margin": "pred_margin_model", "Combined": "pred_combined",
          "Market": "pred_market", "Blend": "pred_blend"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def clean(obj):
    """Make anything JSON-safe: NaN/inf -> None, numpy -> Python, round floats."""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return None if math.isnan(f) or math.isinf(f) else round(f, 4)
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    return obj


def https(url):
    """Logo links from CFBD use http://; GitHub Pages is https, so upgrade them."""
    if not isinstance(url, str) or not url:
        return None
    return "https://" + url[len("http://"):] if url.startswith("http://") else url


def write(name: str, data) -> None:
    SITE.mkdir(parents=True, exist_ok=True)
    path = SITE / name
    path.write_text(json.dumps(clean(data), indent=1, ensure_ascii=False))
    print(f"  wrote {path.relative_to(ROOT)}  ({path.stat().st_size / 1024:.1f} KB)")


def load_json(path: Path):
    return json.loads(path.read_text())


# ---------------------------------------------------------------------------
# Ratings
# ---------------------------------------------------------------------------

def export_ratings(cfg: dict, bracket: dict) -> list[dict]:
    ratings = pd.read_parquet(PROC / f"ratings_{SEASON}.parquet")
    ts = pd.read_parquet(PROC / "team_seasons.parquet")
    ts = ts[ts.season == SEASON].set_index("team")
    games = pd.read_parquet(PROC / "games.parquet")

    # Record through the ratings cutoff (all opponents, including FCS)
    cutoff = pd.Timestamp(cfg["data_cutoff"])
    g = games[(games.season == SEASON) & games.completed & (games.start_date < cutoff)]
    wins, losses = {}, {}
    for _, r in g.iterrows():
        home_won = r.margin > 0
        for team, won in ((r.home_team, home_won), (r.away_team, not home_won)):
            (wins if won else losses)[team] = (wins if won else losses).get(team, 0) + 1

    seed_of = {team: int(s) for s, team in bracket["seeds"].items() if team}

    rows = []
    for team, r in ratings.iterrows():
        info = ts.loc[team] if team in ts.index else pd.Series(dtype=object)
        rows.append({
            "rank": int(r["rank"]),
            "team": team,
            "conference": info.get("conference"),
            "power": r["power"],
            "margin_rating": r["margin_rating"],
            "efficiency": r["efficiency"],
            "net_ppa": r["net_ppa"],
            "net_sr": r["net_sr"],
            "prior": r["prior"],
            "wins": wins.get(team, 0),
            "losses": losses.get(team, 0),
            "cfp_seed": seed_of.get(team),
            "color": info.get("color"),
            "alt_color": info.get("alt_color"),
            "logo": https(info.get("logo")),
        })
    write(f"ratings_{SEASON}.json", {"season": SEASON, "cutoff": cfg["data_cutoff"], "teams": rows})
    return rows


# ---------------------------------------------------------------------------
# Backtest
# ---------------------------------------------------------------------------

def score(df: pd.DataFrame, name: str) -> dict:
    col, pc = MODELS[name], f"p_{name}"
    y = (df.margin > 0).astype(int)
    p = df[pc].clip(1e-6, 1 - 1e-6)
    return {"model": name, "games": len(df),
            "mae": (df[col] - df.margin).abs().mean(),
            "brier": ((p - y) ** 2).mean(),
            "log_loss": -(y * np.log(p) + (1 - y) * np.log(1 - p)).mean(),
            "picks_correct": ((df[col] > 0) == (df.margin > 0)).mean()}


def export_backtest(cfg: dict) -> dict:
    bt = pd.read_parquet(PROC / "backtest_predictions.parquet")
    need = list(MODELS.values()) + [f"p_{n}" for n in MODELS]
    common = bt[bt.completed & (bt.margin != 0)].dropna(subset=need).copy()
    test = common[common.season.isin(TEST)].copy()
    test["phase"] = np.select([test.cfp_game, test.season_type == "postseason"], ["CFP", "bowls"], "regular")

    overall = [score(test, n) for n in MODELS]
    by_season = [{"season": int(s), **score(common[common.season == s], n)}
                 for s in sorted(common.season.unique()) for n in MODELS]
    by_bucket = [{"bucket": b, **score(test[test.bucket == b], n)}
                 for b in ["early", "mid", "late", "post"] for n in MODELS if (test.bucket == b).any()]
    by_phase = [{"phase": ph, **score(test[test.phase == ph], n)}
                for ph in ["regular", "bowls", "CFP"] for n in MODELS if (test.phase == ph).any()]

    test["bin"] = pd.cut(test.p_Combined, np.linspace(0, 1, 11))
    cal = (test.groupby("bin", observed=True)
               .agg(predicted=("p_Combined", "mean"), actual=("margin", lambda m: (m > 0).mean()),
                    n=("margin", "size")).reset_index(drop=True))

    out = {
        "test_seasons": [TEST[0], TEST[-1]],
        "overall": overall,
        "by_season": by_season,
        "by_bucket": by_bucket,
        "by_phase": by_phase,
        "calibration_combined": cal.to_dict("records"),
        "blend_alpha": cfg.get("blend_alpha"),
        "settings": {k: cfg.get(k) for k in ["lam_margin", "cap", "lam_efficiency", "sigma_combined",
                                             "sigma_market", "hfa_current"]},
        "combiner_weights": cfg.get("combiner_all_buckets"),
        "prior_weights": cfg.get("prior_coefs"),
    }
    write("backtest.json", out)
    return out


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    cfg = load_json(ROOT / "config" / f"model_{SEASON}.json")
    bracket = load_json(ROOT / "config" / f"bracket_{SEASON}.json")
    blank = [s for s, t in bracket["seeds"].items() if not t]
    if blank:
        raise SystemExit(f"Seeds {blank} are blank in config/bracket_{SEASON}.json")

    print("Exporting site data...")
    ratings = export_ratings(cfg, bracket)
    backtest = export_backtest(cfg)

    needed = [f"bracket_{SEASON}.json", "eda_findings.json", f"ratings_{SEASON}.json", "backtest.json"]
    missing = [n for n in needed if not (SITE / n).exists()]

    top_txt = ", ".join("{} ({:.1f})".format(r["team"], r["power"]) for r in ratings[:5])
    comb = next(r for r in backtest["overall"] if r["model"] == "Combined")
    mkt = next(r for r in backtest["overall"] if r["model"] == "Market")
    print("\nCheck:")
    print(f"  top 5: {top_txt}")
    print(f"  backtest Brier: model {comb['brier']:.4f} vs Vegas {mkt['brier']:.4f}")
    if missing:
        print(f"  ! missing in site/data: {missing} (bracket: notebook 03, eda_findings: notebook 01)")
    else:
        print(f"  site/data has everything the site needs: {', '.join(needed)}")


if __name__ == "__main__":
    main()
