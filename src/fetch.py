"""
fetch.py - Pull raw data from the CollegeFootballData.com (CFBD) API.

Design goals ("be polite with the calls"):
  * Every response is cached to data/raw/ as JSON. A file that exists is never
    fetched again, so re-running the script costs zero calls.
  * Finished seasons are treated as frozen. Only the current season can be
    refreshed, and only when you ask for it (--refresh-current).
  * Before calling, the script plans every request, checks your remaining
    monthly quota via /info, and refuses to start if the plan doesn't fit.
  * Requests are spaced out (default 1.5 s), and 429 / 5xx responses are
    retried with exponential backoff that honours Retry-After.
  * Every call is appended to data/raw/_call_log.csv so you can audit usage.

Usage (from the repo root):
  python src/fetch.py --dry-run            # show the plan, make no calls
  python src/fetch.py                      # pull everything that's missing
  python src/fetch.py --only games lines   # pull just some datasets
  python src/fetch.py --refresh-current    # re-pull the current season
  python src/fetch.py --box-scores         # also pull per-week box scores

The API key is read from the CFBD_API_KEY environment variable or from a
.env file in the repo root (see .env.example).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import requests

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
CALL_LOG = RAW_DIR / "_call_log.csv"

BASE_URL = os.environ.get("CFBD_BASE_URL", "https://api.collegefootballdata.com")
FIRST_SEASON = 2014          # first season of the College Football Playoff
CURRENT_SEASON = 2026        # update each year
DEFAULT_DELAY = 1.5          # seconds between requests
MAX_RETRIES = 4
TIMEOUT = 60                 # seconds per request
DEFAULT_RESERVE = 50         # calls to always leave unspent in your monthly quota


# ---------------------------------------------------------------------------
# Dataset definitions
# ---------------------------------------------------------------------------

@dataclass
class Dataset:
    """One CFBD endpoint pulled once per season."""
    name: str                                  # folder name under data/raw/
    path: str                                  # API path
    params: Callable[[int], dict]              # season -> query params
    description: str
    first_season: int = FIRST_SEASON
    optional: bool = False                     # only pulled when asked for
    leaky: bool = False                        # end-of-season numbers; never use as model inputs


DATASETS: list[Dataset] = [
    Dataset("games", "/games",
            lambda y: {"year": y, "seasonType": "both"},
            "Every game: scores, week, home/neutral site, conferences, divisions"),
    Dataset("advanced_game_stats", "/stats/game/advanced",
            lambda y: {"year": y, "seasonType": "both", "excludeGarbageTime": "true"},
            "Per-game efficiency (PPA/EPA, success rate, explosiveness, havoc), garbage time removed"),
    Dataset("lines", "/lines",
            lambda y: {"year": y, "seasonType": "both"},
            "Betting lines from several sportsbooks (spread, total, moneyline)"),
    Dataset("talent", "/talent",
            lambda y: {"year": y},
            "247 team talent composite (preseason prior)", first_season=2015),
    Dataset("returning_production", "/player/returning",
            lambda y: {"year": y},
            "Returning production by team (preseason prior)"),
    Dataset("fbs_teams", "/teams/fbs",
            lambda y: {"year": y},
            "FBS membership and conference for that season"),
    Dataset("calendar", "/calendar",
            lambda y: {"year": y},
            "Week start/end dates (needed for box scores and as-of-date logic)"),
    Dataset("rankings", "/rankings",
            lambda y: {"year": y, "seasonType": "both"},
            "AP, Coaches and CFP rankings by week"),
    Dataset("sp_ratings", "/ratings/sp",
            lambda y: {"year": y},
            "SP+ ratings (comparison only)", leaky=True),
    Dataset("fpi_ratings", "/ratings/fpi",
            lambda y: {"year": y},
            "ESPN FPI ratings (comparison only)", leaky=True),
    Dataset("srs_ratings", "/ratings/srs",
            lambda y: {"year": y},
            "SRS ratings (comparison only)", leaky=True),
]

DATASET_NAMES = [d.name for d in DATASETS] + ["box_scores"]


# ---------------------------------------------------------------------------
# Request planning
# ---------------------------------------------------------------------------

@dataclass
class Request:
    dataset: str
    path: str
    params: dict
    out_file: Path
    season: int
    refresh: bool = False

    def label(self) -> str:
        extra = {k: v for k, v in self.params.items() if k != "year"}
        return f"{self.dataset} {self.season} {extra if extra else ''}".strip()


def out_path(dataset: str, season: int, suffix: str = "") -> Path:
    name = f"{season}{('_' + suffix) if suffix else ''}.json"
    return RAW_DIR / dataset / name


def needs_fetch(path: Path, season: int, refresh_current: bool) -> tuple[bool, bool]:
    """Return (fetch?, is_refresh?)."""
    if not path.exists():
        return True, False
    if refresh_current and season == CURRENT_SEASON:
        return True, True
    return False, False


def plan_season_requests(datasets: list[Dataset], seasons: list[int],
                         refresh_current: bool) -> list[Request]:
    plan = []
    for ds in datasets:
        for y in seasons:
            if y < ds.first_season:
                continue
            path = out_path(ds.name, y)
            fetch, refresh = needs_fetch(path, y, refresh_current)
            if fetch:
                plan.append(Request(ds.name, ds.path, ds.params(y), path, y, refresh))
    return plan


def plan_box_score_requests(seasons: list[int], refresh_current: bool) -> tuple[list[Request], list[int]]:
    """
    /games/teams needs a week when filtering by year, so box scores cost one
    call per week. Weeks come from the cached calendar files. Seasons whose
    calendar isn't cached yet are returned separately so the caller can say so.
    """
    plan, missing_calendar = [], []
    for y in seasons:
        cal_file = out_path("calendar", y)
        if not cal_file.exists():
            missing_calendar.append(y)
            continue
        weeks = json.loads(cal_file.read_text())
        seen = set()
        for w in weeks:
            st = w.get("seasonType")
            wk = w.get("week")
            if st not in ("regular", "postseason") or wk is None or (st, wk) in seen:
                continue
            seen.add((st, wk))
            path = out_path("box_scores", y, f"{st}_w{wk:02d}")
            fetch, refresh = needs_fetch(path, y, refresh_current)
            if fetch:
                params = {"year": y, "week": wk, "seasonType": st}
                plan.append(Request("box_scores", "/games/teams", params, path, y, refresh))
    return plan, missing_calendar


# ---------------------------------------------------------------------------
# HTTP client
# ---------------------------------------------------------------------------

class FatalAPIError(RuntimeError):
    def __init__(self, message: str, status=None):
        super().__init__(message)
        self.status = status


class CFBDClient:
    def __init__(self, api_key: str, delay: float):
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "cfp-predictor-2026 (personal research project)",
        })
        self.delay = delay
        self._last_call = 0.0
        self.calls_made = 0

    def _wait(self):
        elapsed = time.monotonic() - self._last_call
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)

    def get(self, path: str, params: dict | None = None):
        url = BASE_URL + path
        for attempt in range(MAX_RETRIES + 1):
            self._wait()
            self._last_call = time.monotonic()
            try:
                resp = self.session.get(url, params=params, timeout=TIMEOUT)
            except requests.RequestException as e:
                status, size = "network-error", 0
                log_call(path, params, status, size)
                if attempt == MAX_RETRIES:
                    raise FatalAPIError(f"Network error on {path}: {e}") from e
                backoff(attempt, None, f"network error ({e.__class__.__name__})")
                continue

            self.calls_made += 1
            log_call(path, params, resp.status_code, len(resp.content))

            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in (401, 403):
                raise FatalAPIError(
                    f"{resp.status_code} on {path}. Check CFBD_API_KEY, or this endpoint "
                    f"may need a higher Patreon tier. Response: {resp.text[:200]}",
                    status=resp.status_code)
            if resp.status_code == 429:
                if attempt == MAX_RETRIES:
                    raise FatalAPIError("Still rate-limited after retries. Monthly quota may be used up; "
                                        "run with --dry-run to see what's left to pull.")
                backoff(attempt, resp.headers.get("Retry-After"), "rate limited (429)")
                continue
            if 500 <= resp.status_code < 600:
                if attempt == MAX_RETRIES:
                    raise FatalAPIError(f"Server error {resp.status_code} on {path} after retries.")
                backoff(attempt, resp.headers.get("Retry-After"), f"server error {resp.status_code}")
                continue
            # Other 4xx: our request is wrong; retrying won't help.
            raise FatalAPIError(f"{resp.status_code} on {path} {params}: {resp.text[:300]}")
        raise FatalAPIError("unreachable")


def backoff(attempt: int, retry_after: str | None, reason: str):
    wait = 2 ** (attempt + 1) * 2          # 4, 8, 16, 32 s
    if retry_after:
        try:
            wait = max(wait, float(retry_after))
        except ValueError:
            pass
    print(f"    {reason}; waiting {wait:.0f}s before retry {attempt + 1}/{MAX_RETRIES}")
    time.sleep(wait)


def log_call(path: str, params: dict | None, status, size: int):
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    new = not CALL_LOG.exists()
    with CALL_LOG.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["timestamp_utc", "path", "params", "status", "bytes"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    path, json.dumps(params or {}, sort_keys=True), status, size])


def write_json_atomic(path: Path, data) -> None:
    """Write to a temp file, then rename, so an interrupted run never leaves
    a half-written file that would later be mistaken for a cached result."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Setup helpers
# ---------------------------------------------------------------------------

def load_api_key() -> str | None:
    key = os.environ.get("CFBD_API_KEY")
    if key:
        return key.strip()
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line.startswith("CFBD_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def check_quota(client: CFBDClient) -> int | None:
    """Return remaining monthly calls, or None if /info isn't available.
    A rejected key raises, so no further calls are spent."""
    try:
        info = client.get("/info")
    except FatalAPIError as e:
        if e.status in (401, 403):
            raise

        print(f"  Could not read quota from /info ({e}). Continuing without a quota check.")
        return None
    if not info:
        print("  /info returned nothing (key not recognised?).")
        return None
    tier = info.get("tierName") or info.get("patronLevel")
    remaining = info.get("remainingCalls")
    limit = info.get("monthlyLimit")
    print(f"  Tier: {tier} | remaining this month: {remaining} of {limit}")
    return remaining


def summarize(data) -> str:
    if isinstance(data, list):
        return f"{len(data):,} rows"
    if isinstance(data, dict):
        return f"object with {len(data)} keys"
    return type(data).__name__


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Polite, cached CFBD data pull.")
    p.add_argument("--start", type=int, default=FIRST_SEASON, help="first season (default 2014)")
    p.add_argument("--end", type=int, default=CURRENT_SEASON, help="last season (default 2026)")
    p.add_argument("--only", nargs="+", choices=DATASET_NAMES, metavar="NAME",
                   help=f"limit to these datasets: {', '.join(DATASET_NAMES)}")
    p.add_argument("--box-scores", action="store_true",
                   help="also pull per-week team box scores (~18 calls per season)")
    p.add_argument("--refresh-current", action="store_true",
                   help=f"re-pull files for the current season ({CURRENT_SEASON})")
    p.add_argument("--dry-run", action="store_true", help="show the plan and exit; no API calls")
    p.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="seconds between calls")
    p.add_argument("--reserve", type=int, default=DEFAULT_RESERVE,
                   help="monthly calls to leave unspent (default 50)")
    p.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    seasons = list(range(args.start, args.end + 1))

    wanted = set(args.only) if args.only else {d.name for d in DATASETS}
    if args.box_scores:
        wanted.add("box_scores")
    datasets = [d for d in DATASETS if d.name in wanted]

    # Box scores need calendars; make sure those get pulled first in the same run.
    if "box_scores" in wanted and not any(d.name == "calendar" for d in datasets):
        datasets.append(next(d for d in DATASETS if d.name == "calendar"))

    plan = plan_season_requests(datasets, seasons, args.refresh_current)

    box_pending_calendar: list[int] = []
    if "box_scores" in wanted:
        box_plan, box_pending_calendar = plan_box_score_requests(seasons, args.refresh_current)
        plan += box_plan

    # ---- Report the plan -------------------------------------------------
    print(f"\nSeasons {seasons[0]}-{seasons[-1]} | datasets: {', '.join(sorted(wanted))}")
    if not plan and not box_pending_calendar:
        print("Everything requested is already cached. 0 calls needed.")
        return 0

    by_ds: dict[str, int] = {}
    for r in plan:
        by_ds[r.dataset] = by_ds.get(r.dataset, 0) + 1
    print("\nPlanned calls:")
    for name, n in by_ds.items():
        print(f"  {name:<22} {n:>4}")
    est_box = 18 * len(box_pending_calendar)
    if box_pending_calendar:
        print(f"  {'box_scores':<22} ~{est_box:>3}  (planned after calendars for "
              f"{len(box_pending_calendar)} season(s) are pulled)")
    total = len(plan) + est_box
    print(f"  {'TOTAL':<22} {total:>4}  (+1 for the /info quota check)")
    print(f"  Estimated time: ~{total * args.delay / 60:.1f} min at {args.delay}s spacing")

    if args.dry_run:
        print("\nDry run: no calls made.")
        return 0

    # ---- Key and quota ---------------------------------------------------
    api_key = load_api_key()
    if not api_key:
        print("\nNo API key found. Set CFBD_API_KEY or add it to .env (see .env.example).")
        return 1

    client = CFBDClient(api_key, args.delay)
    print("\nChecking quota...")
    try:
        remaining = check_quota(client)
    except FatalAPIError as e:
        print(f"  API key rejected: {e}\nNo data calls made.")
        return 1
    if remaining is not None and total + 1 > remaining - args.reserve:
        print(f"\nPlan needs ~{total} calls but only {remaining} remain "
              f"(keeping {args.reserve} in reserve). Narrow it with --only / --start / --end, "
              f"or lower --reserve.")
        return 1

    if not args.yes:
        ans = input(f"\nMake ~{total} calls? [y/N] ").strip().lower()
        if ans not in ("y", "yes"):
            print("Cancelled.")
            return 0

    # ---- Execute ---------------------------------------------------------
    def run(requests_: list[Request]) -> bool:
        for i, r in enumerate(requests_, 1):
            tag = " (refresh)" if r.refresh else ""
            print(f"[{i}/{len(requests_)}] {r.label()}{tag} ... ", end="", flush=True)
            try:
                data = client.get(r.path, r.params)
            except FatalAPIError as e:
                print(f"FAILED\n  {e}")
                return False
            write_json_atomic(r.out_file, data)
            note = "  <- empty; may be normal for this season" if data == [] else ""
            print(f"{summarize(data)}{note}")
        return True

    ok = run(plan)

    # Box scores for seasons whose calendars were only just pulled.
    if ok and box_pending_calendar:
        extra, still_missing = plan_box_score_requests(box_pending_calendar, args.refresh_current)
        if still_missing:
            print(f"Calendars still missing for {still_missing}; skipping their box scores.")
        if extra:
            print(f"\nBox scores: {len(extra)} more calls")
            ok = run(extra)

    print(f"\nDone. {client.calls_made} API calls made this run. Log: {CALL_LOG.relative_to(ROOT)}")
    if not ok:
        print("Stopped early. Re-run the same command to resume; cached files are skipped.")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrupted. Re-run to resume; finished files are kept.")
        sys.exit(130)