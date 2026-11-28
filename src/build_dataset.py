"""Turn raw match files into clean tables.

Outputs (data/processed/):
  teams.csv        one row per club: team_key (join key), display name, short code, aliases
  matches.csv      one row per finished league match (home/away wide format)
  team_matches.csv one row per team per match (long format, "for"/"against" stats)
  fixtures.csv     upcoming league fixtures (match_key joins to odds data)

match_key = "<YYYY-MM-DD>_<home team_key>_<away team_key>" (date in UTC) so another
tool (e.g. a bookmaker odds scraper) can join on it after mapping team names via
teams.csv aliases.
"""
from __future__ import annotations

from pathlib import Path

import warnings

import pandas as pd

warnings.simplefilter("ignore", pd.errors.PerformanceWarning)

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed"
CURRENT_SEASON = "2026-2027"

# FPL team code -> (team_key, full name, aliases commonly used by bookmakers)
TEAMS = {
    3: ("arsenal", "Arsenal", ["Arsenal FC", "Arsenal London"]),
    7: ("aston-villa", "Aston Villa", ["Aston Villa FC", "A. Villa"]),
    91: ("bournemouth", "AFC Bournemouth", ["Bournemouth", "AFC Bournemouth"]),
    94: ("brentford", "Brentford", ["Brentford FC"]),
    36: ("brighton", "Brighton & Hove Albion", ["Brighton", "Brighton and Hove Albion", "Brighton & Hove"]),
    90: ("burnley", "Burnley", ["Burnley FC"]),
    8: ("chelsea", "Chelsea", ["Chelsea FC"]),
    9: ("coventry-city", "Coventry City", ["Coventry", "Coventry City FC"]),
    31: ("crystal-palace", "Crystal Palace", ["Crystal Palace FC", "C. Palace"]),
    11: ("everton", "Everton", ["Everton FC"]),
    54: ("fulham", "Fulham", ["Fulham FC"]),
    88: ("hull-city", "Hull City", ["Hull", "Hull City AFC"]),
    40: ("ipswich-town", "Ipswich Town", ["Ipswich", "Ipswich Town FC"]),
    2: ("leeds-united", "Leeds United", ["Leeds", "Leeds Utd"]),
    13: ("leicester-city", "Leicester City", ["Leicester"]),
    14: ("liverpool", "Liverpool", ["Liverpool FC"]),
    43: ("manchester-city", "Manchester City", ["Man City", "Man. City", "Manchester City FC"]),
    1: ("manchester-united", "Manchester United", ["Man Utd", "Man United", "Man. United", "Manchester Utd"]),
    4: ("newcastle-united", "Newcastle United", ["Newcastle", "Newcastle Utd"]),
    17: ("nottingham-forest", "Nottingham Forest", ["Nott'm Forest", "Nottm Forest", "Nott. Forest", "Forest"]),
    20: ("southampton", "Southampton", ["Southampton FC"]),
    6: ("tottenham-hotspur", "Tottenham Hotspur", ["Spurs", "Tottenham", "Tottenham Hotspur FC"]),
    56: ("sunderland", "Sunderland", ["Sunderland AFC"]),
    21: ("west-ham-united", "West Ham United", ["West Ham", "West Ham Utd"]),
    39: ("wolves", "Wolverhampton Wanderers", ["Wolves", "Wolverhampton"]),
}

# stat name in long table -> raw column suffix
STATS = {
    "goals": "score",
    "xg": "expected_goals_xg",
    "possession": "possession",
    "shots": "total_shots",
    "shots_on_target": "shots_on_target",
    "corners": "corners",
    "fouls": "fouls_committed",
    "yellow_cards": "yellow_cards",
    "red_cards": "red_cards",
    "tackles_won": "tackles_won",
    "interceptions": "interceptions",
    "passes": "passes",
    "accurate_passes": "accurate_passes",
    "pass_accuracy": "accurate_passes_pct",
    "big_chances": "big_chances",
    "big_chances_missed": "big_chances_missed",
    "xgot": "xg_on_target_xgot",
    "own_half_passes": "own_half",
    "opp_half_passes": "opposition_half",
    "touches_opp_box": "touches_in_opposition_box",
    "offsides": "offsides",
    "saves": "keeper_saves",
    "clearances": "clearances",
    "duels_won": "duels_won",
}


def load_season(season: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = RAW / season
    mfiles = sorted(d.glob("matches_*.csv"))
    m = pd.concat([pd.read_csv(f) for f in mfiles if f.stat().st_size > 50], ignore_index=True)
    ffiles = sorted(d.glob("fixtures_GW*.csv"))
    f = (pd.concat([pd.read_csv(x) for x in ffiles if x.stat().st_size > 50], ignore_index=True)
         if ffiles else pd.DataFrame(columns=m.columns))
    return m.assign(season=season), f.assign(season=season)


def tidy(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["kickoff_time"] = pd.to_datetime(df["kickoff_time"], utc=True, format="mixed")
    for side in ("home", "away"):
        df[f"{side}_team"] = df[f"{side}_team"].astype(int)
        df[f"{side}_key"] = df[f"{side}_team"].map(lambda c: TEAMS[c][0])
        df[f"{side}_name"] = df[f"{side}_team"].map(lambda c: TEAMS[c][1])
    df["date"] = df["kickoff_time"].dt.strftime("%Y-%m-%d")
    df["match_key"] = df["date"] + "_" + df["home_key"] + "_" + df["away_key"]
    return df


PLAYER_STATS = ["recoveries", "final_third_passes", "chances_created", "dispossessed", "was_fouled"]


def player_team_stats(long: pd.DataFrame) -> pd.DataFrame:
    """Sum player match stats to team level (current season only).

    A player's club comes from players.csv; rows are kept only when that club is
    one of the two teams in the match, so mid-season transfers cannot leak."""
    d = RAW / CURRENT_SEASON
    files = [f for f in sorted(d.glob("playermatchstats_GW*.csv")) if f.stat().st_size > 50]
    if not files or not (d / "players.csv").exists():
        return pd.DataFrame(columns=["match_id", "team", *PLAYER_STATS])
    pms = pd.concat([pd.read_csv(f) for f in files], ignore_index=True).drop_duplicates(["player_id", "match_id"])
    players = pd.read_csv(d / "players.csv")[["player_id", "team_code"]]
    pms = pms.merge(players, on="player_id", how="left")
    pms["team"] = pms.team_code.map(lambda c: TEAMS[int(c)][0] if pd.notna(c) and int(c) in TEAMS else None)
    valid = long[["match_id", "team"]].drop_duplicates()
    pms = pms.merge(valid, on=["match_id", "team"], how="inner")
    return pms.groupby(["match_id", "team"], as_index=False)[PLAYER_STATS].sum(min_count=1)


def to_long(m: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for side, opp in (("home", "away"), ("away", "home")):
        r = pd.DataFrame({
            "match_key": m["match_key"], "match_id": m["match_id"], "season": m["season"], "gameweek": m["gameweek"],
            "kickoff_time": m["kickoff_time"], "team": m[f"{side}_key"], "opponent": m[f"{opp}_key"],
            "is_home": int(side == "home"), "elo": m[f"{side}_team_elo"], "opp_elo": m[f"{opp}_team_elo"],
        })
        for name, col in STATS.items():
            r[name] = m[f"{side}_{col}"]
            r[f"opp_{name}"] = m[f"{opp}_{col}"]
        rows.append(r)
    long = pd.concat(rows, ignore_index=True)
    long["points"] = (3 * (long.goals > long.opp_goals) + (long.goals == long.opp_goals)).astype(int)
    long["result"] = long.points.map({3: "W", 1: "D", 0: "L"})
    return long.sort_values(["kickoff_time", "match_key", "is_home"], ascending=[True, True, False])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ms, fs = [], []
    for season in sorted(p.name for p in RAW.iterdir() if p.is_dir() and p.name[:4].isdigit()):
        m, f = load_season(season)
        ms.append(m)
        fs.append(f)
    allm = pd.concat(ms, ignore_index=True)
    allm = allm[allm["home_team"].notna() & allm["away_team"].notna()]
    allm = tidy(allm)
    allm = allm.drop_duplicates("match_key", keep="last")

    played = allm[(allm["finished"] == True) & allm["home_score"].notna() & allm["home_corners"].notna()].copy()
    played = played.sort_values("kickoff_time")

    fx = pd.concat(fs, ignore_index=True)
    fx = fx[(fx["season"] == CURRENT_SEASON) & fx["home_team"].notna()]
    fx = tidy(fx).drop_duplicates("match_key", keep="last")
    fx = fx[~fx["match_key"].isin(played["match_key"])].sort_values("kickoff_time")

    cur_codes = set(pd.read_csv(RAW / CURRENT_SEASON / "teams.csv")["code"])
    teams = pd.DataFrame([
        {"team_key": k, "name": n, "fpl_code": c, "in_current_season": c in cur_codes,
         "aliases": "|".join(dict.fromkeys([n, *a]))}
        for c, (k, n, a) in TEAMS.items()
    ])
    short = pd.read_csv(RAW / CURRENT_SEASON / "teams.csv")[["code", "short_name"]]
    teams = teams.merge(short, left_on="fpl_code", right_on="code", how="left").drop(columns="code")
    teams.sort_values("name").to_csv(OUT / "teams.csv", index=False)

    keep = ["match_key", "season", "gameweek", "kickoff_time", "date", "home_key", "away_key",
            "home_name", "away_name", "home_team_elo", "away_team_elo", "match_url"]
    stat_cols = [f"{s}_{c}" for c in STATS.values() for s in ("home", "away")]
    played[keep + stat_cols].to_csv(OUT / "matches.csv", index=False)
    long = to_long(played)
    long = long.merge(player_team_stats(long), on=["match_id", "team"], how="left")
    for c in PLAYER_STATS:
        long = long.merge(long[["match_id", "team", c]].rename(columns={"team": "opponent", c: f"opp_{c}"}),
                          on=["match_id", "opponent"], how="left")
    long.to_csv(OUT / "team_matches.csv", index=False)
    fx[["match_key", "season", "gameweek", "kickoff_time", "date", "home_key", "away_key",
        "home_name", "away_name", "home_team_elo", "away_team_elo"]].to_csv(OUT / "fixtures.csv", index=False)

    cur = played[played.season == CURRENT_SEASON]
    print(f"matches: {len(played)} total, {len(cur)} this season (last {cur.kickoff_time.max()})")
    print(f"upcoming fixtures: {len(fx)}")


if __name__ == "__main__":
    main()
