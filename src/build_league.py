"""Fetch and build tables for the Championship, La Liga, Bundesliga, Serie A and Ligue 1
(and goal timing for the Premier League).

Usage: python3 src/build_league.py [championship laliga bundesliga seriea ligue1] [--no-fetch]

Writes data/processed/<league>/teams.csv, team_matches.csv, fixtures.csv, timing.csv
in the same layout the Premier League pipeline uses, so model.py and profiles.py
can run on any league.
"""
from __future__ import annotations

import io
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from leagues import EPL_OM, HIST_URL, LEAGUES, OM_BASE  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROC = ROOT / "data" / "processed"
CURRENT_SEASON = "2026-2027"
SEASON_START = {"2024-2025": "2024-07-01", "2025-2026": "2025-07-01", "2026-2027": "2026-07-01"}
BASIC = ["goals", "shots", "shots_on_target", "fouls", "corners", "yellow_cards", "red_cards"]


def get(url: str, retries: int = 4) -> bytes | None:
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except Exception:
            pass
        time.sleep(2 ** attempt)
    raise RuntimeError(f"failed to download {url}")


def fetch(leagues: list[str]) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    hist = pd.read_csv(io.BytesIO(get(HIST_URL)), low_memory=False)
    divs = [LEAGUES[l]["div"] for l in LEAGUES]
    hist = hist[hist.Division.isin(divs) & (hist.MatchDate >= "2024-07-01") & (hist.MatchDate < "2026-07-01")]
    hist.to_csv(RAW / "history_other_leagues.csv", index=False)
    for key in [*leagues, "epl"]:
        folder = EPL_OM if key == "epl" else LEAGUES[key]["om"]
        out = RAW / ("epl_timing" if key == "epl" else key)
        out.mkdir(parents=True, exist_ok=True)
        for f in ("results", "fixtures", "goals"):
            b = get(f"{OM_BASE}/{folder}/{f}_2627.csv")
            if b:
                (out / f"{f}_2627.csv").write_bytes(b)
    print(f"history rows: {len(hist)}")


def season_of(date: str) -> str:
    for s in sorted(SEASON_START, reverse=True):
        if date >= SEASON_START[s]:
            return s
    return "2024-2025"


def ascii_name(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def wide_from_history(hist: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    h2key = {v[1]: v[0] for v in cfg["teams"].values()}
    for a, b in cfg.get("hist_aliases", {}).items():
        h2key.setdefault(a, h2key.get(b))
    def key(n):  # clubs relegated before 2026/27 keep a slug of their history name
        return h2key.get(n) or ascii_name(n).lower().replace("'", "").replace(" ", "-")
    w = pd.DataFrame({
        "date": hist.MatchDate, "time": hist.MatchTime.astype(str).str[:5],
        "home_key": hist.HomeTeam.map(key), "away_key": hist.AwayTeam.map(key),
        "home_name": hist.HomeTeam, "away_name": hist.AwayTeam,
        "home_goals": hist.FTHome, "away_goals": hist.FTAway, "home_ht": hist.HTHome, "away_ht": hist.HTAway,
        "home_shots": hist.HomeShots, "away_shots": hist.AwayShots, "home_shots_on_target": hist.HomeTarget,
        "away_shots_on_target": hist.AwayTarget, "home_fouls": hist.HomeFouls, "away_fouls": hist.AwayFouls,
        "home_corners": hist.HomeCorners, "away_corners": hist.AwayCorners, "home_yellow_cards": hist.HomeYellow,
        "away_yellow_cards": hist.AwayYellow, "home_red_cards": hist.HomeRed, "away_red_cards": hist.AwayRed,
        "gameweek": np.nan, "goal_minutes": np.nan,
    })
    return w


def wide_from_om(r: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    tk = {k: v[0] for k, v in cfg["teams"].items()}
    missing = (set(r.home) | set(r.away)) - set(tk)
    if missing:
        raise SystemExit(f"{cfg['name']}: add these open-matchday team names to leagues.py: {sorted(missing)}")
    return pd.DataFrame({
        "date": r.date, "time": r.time.fillna("15:00").astype(str).str[:5],
        "home_key": r.home.map(tk), "away_key": r.away.map(tk), "home_name": r.home, "away_name": r.away,
        "home_goals": r.ft_home, "away_goals": r.ft_away, "home_ht": r.ht_home, "away_ht": r.ht_away,
        "home_shots": r.home_shots, "away_shots": r.away_shots, "home_shots_on_target": r.home_target,
        "away_shots_on_target": r.away_target, "home_fouls": r.home_fouls, "away_fouls": r.away_fouls,
        "home_corners": r.home_corners, "away_corners": r.away_corners, "home_yellow_cards": r.home_yellow,
        "away_yellow_cards": r.away_yellow, "home_red_cards": r.home_red, "away_red_cards": r.away_red,
        "home_corners_1h": r.home_corners_1h, "away_corners_1h": r.away_corners_1h,
        "gameweek": r.gw, "goal_minutes": r.goal_minutes,
    })


def to_long(w: pd.DataFrame, per_round: int = 10) -> pd.DataFrame:
    w = w.copy()
    w["kickoff_time"] = pd.to_datetime(w.date + " " + w.time, utc=True, errors="coerce").fillna(pd.to_datetime(w.date, utc=True))
    w["season"] = w.date.map(season_of)
    w["match_key"] = w.date + "_" + w.home_key + "_" + w.away_key
    if w.gameweek.isna().any():  # history has no rounds: number each team's matches within the season
        w = w.sort_values("kickoff_time")
        w["gameweek"] = w.gameweek.fillna(w.groupby("season").cumcount() // per_round + 1)
    rows = []
    for side, opp in (("home", "away"), ("away", "home")):
        r = pd.DataFrame({"match_key": w.match_key, "match_id": w.match_key, "season": w.season, "gameweek": w.gameweek,
                          "kickoff_time": w.kickoff_time, "team": w[f"{side}_key"], "opponent": w[f"{opp}_key"],
                          "is_home": int(side == "home")})
        for s in BASIC:
            r[s] = w[f"{side}_{s}"].values
            r[f"opp_{s}"] = w[f"{opp}_{s}"].values
        r["goals_1h"], r["opp_goals_1h"] = w[f"{side}_ht"].values, w[f"{opp}_ht"].values
        r["goals_2h"], r["opp_goals_2h"] = r.goals - r.goals_1h, r.opp_goals - r.opp_goals_1h
        if "home_corners_1h" in w:
            r["corners_1h"], r["opp_corners_1h"] = w[f"{side}_corners_1h"].values, w[f"{opp}_corners_1h"].values
            r["corners_2h"], r["opp_corners_2h"] = r.corners - r.corners_1h, r.opp_corners - r.opp_corners_1h
        r["goal_minutes"] = w.goal_minutes.values
        rows.append(r)
    long = pd.concat(rows, ignore_index=True)
    long["points"] = (3 * (long.goals > long.opp_goals) + (long.goals == long.opp_goals)).astype(int)
    long["result"] = long.points.map({3: "W", 1: "D", 0: "L"})
    long["has_stats"] = long[BASIC + [f"opp_{s}" for s in BASIC]].notna().all(axis=1)
    return long.sort_values(["kickoff_time", "match_key", "is_home"], ascending=[True, True, False])


def build(league: str) -> None:
    cfg = LEAGUES[league]
    out = PROC / league
    out.mkdir(parents=True, exist_ok=True)
    hist = pd.read_csv(RAW / "history_other_leagues.csv", low_memory=False)
    hist = hist[hist.Division == cfg["div"]]
    res = pd.read_csv(RAW / league / "results_2627.csv")
    fx = pd.read_csv(RAW / league / "fixtures_2627.csv")
    w = pd.concat([wide_from_history(hist, cfg), wide_from_om(res, cfg)], ignore_index=True)
    w = w.drop_duplicates(["date", "home_key", "away_key"], keep="last")
    if not cfg.get("corners_by_half", True):
        w[["home_corners_1h", "away_corners_1h"]] = np.nan
    long = to_long(w, cfg.get("matches_per_round", 10))
    long.to_csv(out / "team_matches.csv", index=False)

    tk = {k: v[0] for k, v in cfg["teams"].items()}
    fxw = pd.DataFrame({"date": fx.date, "time": fx.time.fillna("15:00").astype(str).str[:5],
                        "gameweek": fx.gw, "home_key": fx.home.map(tk), "away_key": fx.away.map(tk)})
    fxw = fxw.dropna(subset=["home_key", "away_key"])
    fxw["kickoff_time"] = pd.to_datetime(fxw.date + " " + fxw.time, utc=True, errors="coerce")
    fxw["match_key"] = fxw.date + "_" + fxw.home_key + "_" + fxw.away_key
    fxw = fxw[~fxw.match_key.isin(long.match_key)]
    fxw = fxw[fxw.kickoff_time >= pd.Timestamp.now("UTC") - pd.Timedelta(hours=3)]

    names, shorts = {}, {}
    for om, (k, hname, sc) in cfg["teams"].items():
        names.setdefault(k, om)
        shorts[k] = sc
    cur = sorted(set(long[long.season == CURRENT_SEASON].team) | set(fxw.home_key) | set(fxw.away_key))
    teams = pd.DataFrame([{"team_key": k, "name": names.get(k, k.replace("-", " ").title()), "short_name": shorts.get(k, k[:3].upper()),
                           "in_current_season": k in cur,
                           "aliases": "|".join(dict.fromkeys([names.get(k, k), *[o for o, v in cfg["teams"].items() if v[0] == k],
                                                              *[v[1] for v in cfg["teams"].values() if v[0] == k]]))}
                          for k in sorted(set(long.team) | set(cur))])
    teams.to_csv(out / "teams.csv", index=False)
    nm = dict(zip(teams.team_key, teams.name))
    fxw["home_name"], fxw["away_name"] = fxw.home_key.map(nm), fxw.away_key.map(nm)
    fxw["season"] = CURRENT_SEASON
    fxw["home_team_elo"] = fxw["away_team_elo"] = np.nan
    fxw[["match_key", "season", "gameweek", "kickoff_time", "date", "home_key", "away_key", "home_name", "away_name",
         "home_team_elo", "away_team_elo"]].to_csv(out / "fixtures.csv", index=False)
    c = long[long.season == CURRENT_SEASON]
    print(f"{cfg['name']}: {len(long)//2} matches ({len(c)//2} this season, {int(c.has_stats.sum())//2} with stats), "
          f"{len(fxw)} fixtures, {len(cur)} clubs")


def build_epl_timing() -> None:
    """Goal minutes and corners by half for Premier League matches, keyed to the FPL pipeline's match_key."""
    d = RAW / "epl_timing"
    if not (d / "results_2627.csv").exists():
        return
    r = pd.read_csv(d / "results_2627.csv")
    teams = pd.read_csv(PROC / "teams.csv")
    norm = lambda s: "".join(ch for ch in ascii_name(str(s)).lower().replace("&", "and") if ch.isalnum())
    amap = {}
    for row in teams.itertuples():
        for a in [row.team_key, row.name, *str(row.aliases).split("|")]:
            amap[norm(a)] = row.team_key
    amap.update({norm("Nottingham Forest"): "nottingham-forest", norm("Tottenham Hotspur"): "tottenham-hotspur"})
    r["home_key"], r["away_key"] = r.home.map(lambda n: amap.get(norm(n))), r.away.map(lambda n: amap.get(norm(n)))
    miss = r[r.home_key.isna() | r.away_key.isna()]
    if len(miss):
        print("EPL timing: unmatched names", sorted(set(miss.home) | set(miss.away)))
    r = r.dropna(subset=["home_key", "away_key"])
    out = r[["date", "home_key", "away_key", "ht_home", "ht_away", "home_corners_1h", "away_corners_1h",
             "home_corners_2h", "away_corners_2h", "goal_minutes"]]
    out.to_csv(PROC / "epl_timing.csv", index=False)
    print(f"Premier League timing rows: {len(out)}")


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    leagues = args or list(LEAGUES)
    if "--no-fetch" not in sys.argv:
        fetch(leagues)
    for l in leagues:
        build(l)
    build_epl_timing()


if __name__ == "__main__":
    main()
