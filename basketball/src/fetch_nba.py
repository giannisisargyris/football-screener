"""Fetch NBA schedules, team and player box scores.

Source: sportsdataverse's public NBA data (github.com/sportsdataverse/sportsdataverse-data
releases), rebuilt every day from ESPN's game feed. No key, plain CSV over GitHub:
  - espn_nba_schedules/nba_schedule_<YYYY>.csv         every game, played and upcoming, with points by quarter
  - espn_nba_team_boxscores/team_box_<YYYY>.csv        one row per team per finished game
  - espn_nba_player_boxscores/player_box_<YYYY>.csv    one row per player per finished game
<YYYY> is the year the season ends (2027 = 2026/27). Past seasons never change, so they are
downloaded once (the GitHub workflow keeps data/raw between runs); the current season is
downloaded every run.
"""
from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request

from league import L

RAW = L.root / "data" / "raw"
BASE_URL = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
END_YEARS = [2025, 2026, 2027]      # 2024/25, 2025/26, 2026/27 (current)
CURRENT = END_YEARS[-1]
PLAYER_YEARS = END_YEARS[-2:]        # player box scores: last season and this one
FILES = {
    "schedule": ("espn_nba_schedules", "nba_schedule_{y}.csv"),
    "team": ("espn_nba_team_boxscores", "team_box_{y}.csv"),
    "player": ("espn_nba_player_boxscores", "player_box_{y}.csv"),
}
UA = {"User-Agent": "Mozilla/5.0 (compatible; nba-screener; +https://github.com/giannisisargyris/football-screener)"}


def get(url: str, retries: int = 4) -> bytes:
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"{url}: {last}")


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for y in END_YEARS:
        for kind, (release, pattern) in FILES.items():
            if kind == "player" and y not in PLAYER_YEARS:
                continue
            name = pattern.format(y=y)
            f = RAW / name
            if f.exists() and y != CURRENT and f.stat().st_size > 1000:
                continue
            try:
                body = get(f"{BASE_URL}/{release}/{name}")
            except RuntimeError as e:
                if f.exists():
                    print(f"  {name}: download failed ({e}); keeping the copy from the last run", file=sys.stderr)
                    continue
                raise
            f.write_bytes(body)
            print(f"{name}: {len(body) // 1024} KB")
    (RAW / "SOURCE").write_text("sportsdataverse")


if __name__ == "__main__":
    main()
