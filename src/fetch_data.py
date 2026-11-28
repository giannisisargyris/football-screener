"""Download Premier League match-level team stats.

Source: FPL Core Insights (https://github.com/olbauday/FPL-Core-Insights), an open
dataset refreshed twice daily (07:30 and 17:30 UTC). Its author asks for a link
back when the data is reused, which the screener and README include.

Writes raw CSVs to data/raw/<season>/.
"""
from __future__ import annotations

import sys
import time
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/olbauday/FPL-Core-Insights/main/data"
ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"

# Older seasons use a flat layout; the current season is split by gameweek.
SEASONS = {
    "2024-2025": {"teams": "teams/teams.csv", "matches": ["matches/matches.csv"]},
    "2025-2026": {"teams": "teams.csv", "per_gw": True},
    "2026-2027": {"teams": "teams.csv", "per_gw": True, "player_stats": True},
}


def get(url: str, dest: Path, retries: int = 4) -> bool:
    url = url.replace(" ", "%20")
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                dest.write_bytes(r.read())
            return True
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
        except Exception:
            pass
        time.sleep(2 ** attempt)
    raise RuntimeError(f"failed to download {url}")


def main(seasons: list[str] | None = None) -> None:
    for season, spec in SEASONS.items():
        if seasons and season not in seasons:
            continue
        out = RAW / season
        out.mkdir(parents=True, exist_ok=True)
        get(f"{BASE}/{season}/{spec['teams']}", out / "teams.csv")
        if spec.get("player_stats"):
            get(f"{BASE}/{season}/players.csv", out / "players.csv")
        if spec.get("per_gw"):
            for gw in range(1, 39):
                kinds = ["matches", "fixtures"] + (["playermatchstats"] if spec.get("player_stats") else [])
                for kind in kinds:
                    get(f"{BASE}/{season}/By Tournament/Premier League/GW{gw}/{kind}.csv",
                        out / f"{kind}_GW{gw:02d}.csv")
        else:
            for i, rel in enumerate(spec["matches"]):
                get(f"{BASE}/{season}/{rel}", out / f"matches_all_{i}.csv")
        print(f"{season}: {len(list(out.glob('*.csv')))} files")


if __name__ == "__main__":
    main(sys.argv[1:] or None)
