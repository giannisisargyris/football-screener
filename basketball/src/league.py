"""Which basketball league a run builds, and everything that differs between leagues.

The scripts in this folder are shared by the EuroLeague and NBA screeners. Set
BB_LEAGUE=nba to build the NBA (run_nba.sh does); the default is the EuroLeague.
Each league has its own data, outputs, icons and app folder; models, profiles and
the page itself are the same code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]          # basketball/


@dataclass(frozen=True)
class League:
    key: str                 # app folder and data file name
    name: str                # display name
    root: Path               # data/ and output/ live here
    icons: Path
    logo: Path
    reg_min: int             # regulation minutes
    team_word: str           # "Club" or "Team"
    eff_label: str           # player efficiency stat in the "pir" column
    eff_help: str
    rounds: bool             # regular season played in numbered rounds
    conferences: bool
    theme: str               # theme colour of the installed app
    # Elo: K, home advantage in Elo points, share of the rating kept between seasons
    elo_k: float
    elo_hfa: float
    elo_carry: float
    # market grids used for predictions.csv and the hit-rate tables
    total_grid: tuple[float, float]
    team_grid: tuple[float, float]
    total_lines: list[float] = field(default_factory=list)
    team_lines: list[float] = field(default_factory=list)
    h1_total_line: float = 80.5
    source_html: str = ""


LEAGUES = {
    "euroleague": League(
        key="euroleague", name="EuroLeague", root=BASE, icons=BASE / "icons", logo=BASE / "src" / "logo.svg",
        reg_min=40, team_word="Club", eff_label="PIR", eff_help="PIR is the EuroLeague performance index rating.",
        rounds=True, conferences=False, theme="#e8650f",
        elo_k=22.0, elo_hfa=70.0, elo_carry=0.75,
        total_grid=(130.5, 201), team_grid=(60.5, 106),
        total_lines=[150.5, 155.5, 160.5, 165.5, 170.5, 175.5, 180.5, 185.5],
        team_lines=[70.5, 75.5, 80.5, 85.5, 90.5, 95.5], h1_total_line=80.5,
    ),
    "nba": League(
        key="nba", name="NBA", root=BASE / "nba", icons=BASE / "nba" / "icons", logo=BASE / "nba" / "logo.svg",
        reg_min=48, team_word="Team",
        eff_label="GmSc", eff_help="GmSc is John Hollinger's game score, a one-number box-score rating (about 10 is an average game).",
        rounds=False, conferences=True, theme="#1d5bd8",
        # FiveThirtyEight's NBA settings: K 20, home court 100 Elo points, a quarter regressed to the mean each summer
        elo_k=20.0, elo_hfa=100.0, elo_carry=0.75,
        total_grid=(190.5, 271), team_grid=(85.5, 146),
        total_lines=[210.5, 215.5, 220.5, 225.5, 230.5, 235.5, 240.5, 245.5],
        team_lines=[100.5, 105.5, 110.5, 115.5, 120.5, 125.5], h1_total_line=115.5,
        source_html='ESPN box scores and schedule via <a href="https://github.com/sportsdataverse/sportsdataverse-data" target="_blank" rel="noopener">sportsdataverse</a>',
    ),
}

L = LEAGUES[os.environ.get("BB_LEAGUE", "euroleague").lower()]
