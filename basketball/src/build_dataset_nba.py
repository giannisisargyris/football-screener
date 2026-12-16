"""Turn raw NBA data into the same clean tables as the EuroLeague (nba/data/processed/).

games.csv        one row per finished game (scores, quarters, overtime flag, possessions, pace)
team_games.csv   one row per team per game: box score, the opponent's box score, possessions
player_games.csv one row per player per game (last season and this one)
fixtures.csv     upcoming games of the current season
teams.csv        team_key (standard abbreviation), name, short label, conference, aliases

Only the 30 NBA teams' regular season, play-in and playoff games are kept (no preseason,
All-Star or exhibition games). Keys: season = N<start year> (N2026 = 2026/27);
match_key = <YYYY-MM-DD US date>_<home>_<away>.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from fetch_nba import CURRENT, END_YEARS, PLAYER_YEARS, RAW
from league import L
from teams_nba import INFO, KEY

OUT = L.root / "data" / "processed"
STATS = ["pts", "fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "ast", "stl", "tov", "blk", "pf", "fouls_drawn"]
PHASE = {2: "RS", 3: "PO", 5: "PI"}
SCHED_COLS = ["game_id", "season_type", "start_date", "status_type_completed", "home_abbreviation", "away_abbreviation",
              "home_linescores", "away_linescores", "notes_headline", "neutral_site"]


def season_code(end_year: int) -> str:
    return f"N{end_year - 1}"


def linescore(s) -> list[float]:
    """"[{'value': 27.0, 'period': 1.0} ...]" -> points per period, in order."""
    out = {}
    for chunk in re.findall(r"\{[^{}]*\}", str(s or "")):
        v = re.search(r"'value':\s*([\d.]+)", chunk)
        p = re.search(r"'period':\s*([\d.]+)", chunk)
        if v and p:
            out[int(float(p.group(1)))] = float(v.group(1))
    return [out[k] for k in sorted(out)]


def team_rows(y: int) -> pd.DataFrame:
    t = pd.read_csv(RAW / f"team_box_{y}.csv")
    t = t[t.season_type.isin(PHASE) & t.team_abbreviation.isin(KEY) & t.opponent_team_abbreviation.isin(KEY)].copy()
    t["team"] = t.team_abbreviation.map(KEY)
    t["opp"] = t.opponent_team_abbreviation.map(KEY)
    t["is_home"] = (t.team_home_away == "home").astype(int)
    t["pts"] = t.team_score.astype(int)
    t["fg3m"], t["fg3a"] = t.three_point_field_goals_made, t.three_point_field_goals_attempted
    t["fg2m"] = t.field_goals_made - t.fg3m
    t["fg2a"] = t.field_goals_attempted - t.fg3a
    t["ftm"], t["fta"] = t.free_throws_made, t.free_throws_attempted
    t["oreb"], t["dreb"], t["ast"], t["stl"], t["blk"], t["pf"] = (t.offensive_rebounds, t.defensive_rebounds, t.assists,
                                                                  t.steals, t.blocks, t.fouls)
    t["tov"] = t.total_turnovers.fillna(t.turnovers)
    return t


def poss(r: dict, p: str = "") -> float:
    return r[p + "fg2a"] + r[p + "fg3a"] + 0.44 * r[p + "fta"] - r[p + "oreb"] + r[p + "tov"]


def game_score(d: pd.DataFrame) -> pd.Series:
    """Hollinger's game score."""
    fgm, fga = d.fg2m + d.fg3m, d.fg2a + d.fg3a
    return (d.pts + 0.4 * fgm - 0.7 * fga - 0.4 * (d.fta - d.ftm) + 0.7 * d.oreb + 0.3 * d.dreb
            + d.stl + 0.7 * d.ast + 0.7 * d.blk - 0.4 * d.pf - d.tov).round(1)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    games, tgs, pgs, sched_cur = [], [], [], None
    for y in END_YEARS:
        season = season_code(y)
        sched = pd.read_csv(RAW / f"nba_schedule_{y}.csv", usecols=SCHED_COLS).drop_duplicates("game_id").set_index("game_id")
        if y == CURRENT:
            sched_cur = sched
        t = team_rows(y)
        for gid, d in t.groupby("game_id"):
            if len(d) != 2 or d.is_home.sum() != 1:
                continue
            h = d[d.is_home == 1].iloc[0]
            a = d[d.is_home == 0].iloc[0]
            s = sched.loc[gid] if gid in sched.index else None
            hq = linescore(s.home_linescores) if s is not None else []
            aq = linescore(s.away_linescores) if s is not None else []
            periods = max(len(hq), len(aq), 4)
            if len(hq) < 4 or len(aq) < 4 or sum(hq) != h.pts or sum(aq) != a.pts:
                hq = aq = []
            mins = 48.0 + 5 * (periods - 4)
            when = pd.Timestamp(s.start_date) if s is not None and isinstance(s.start_date, str) else pd.Timestamp(h.game_date_time)
            when = when.tz_convert("UTC") if when.tzinfo else when.tz_localize("UTC")
            date = str(h.game_date)
            hs = {c: float(h[c]) for c in STATS if c != "fouls_drawn"}
            as_ = {c: float(a[c]) for c in STATS if c != "fouls_drawn"}
            hs["fouls_drawn"], as_["fouls_drawn"] = as_["pf"], hs["pf"]
            p = (poss(hs) + poss(as_)) / 2
            phase = PHASE[int(h.season_type)]
            g = {"season": season, "gamecode": int(gid), "round": 0, "phase": phase, "kickoff_utc": when.isoformat(), "date": date,
                 "home": h.team, "away": a.team, "home_pts": int(h.pts), "away_pts": int(a.pts), "minutes": mins, "ot": int(periods > 4),
                 "poss": round(p, 2), "pace": round(p * 48 / mins, 2)}
            for side, q in (("home", hq), ("away", aq)):
                for i in range(4):
                    g[f"{side}_q{i + 1}"] = q[i] if q else np.nan
            g["match_key"] = f"{date}_{g['home']}_{g['away']}"
            games.append(g)
            for is_home, ts, os_, team, opp, q, oq in ((1, hs, as_, g["home"], g["away"], hq, aq), (0, as_, hs, g["away"], g["home"], aq, hq)):
                row = {k: g[k] for k in ("season", "gamecode", "round", "phase", "kickoff_utc", "date", "minutes", "ot", "poss", "pace", "match_key")}
                row.update(team=team, opp=opp, is_home=is_home)
                row.update({c: int(ts[c]) for c in STATS})
                row.update({"opp_" + c: int(os_[c]) for c in STATS})
                for i in range(4):
                    row[f"q{i + 1}"] = q[i] if q else np.nan
                    row[f"opp_q{i + 1}"] = oq[i] if oq else np.nan
                row["won"] = int(ts["pts"] > os_["pts"])
                tgs.append(row)

    G = pd.DataFrame(games).sort_values(["kickoff_utc", "gamecode"]).reset_index(drop=True)
    T = pd.DataFrame(tgs).sort_values(["kickoff_utc", "gamecode", "is_home"], ascending=[True, True, False]).reset_index(drop=True)
    G.to_csv(OUT / "games.csv", index=False)
    T.to_csv(OUT / "team_games.csv", index=False)

    # players
    gi = G.set_index("gamecode")
    for y in PLAYER_YEARS:
        p = pd.read_csv(RAW / f"player_box_{y}.csv", low_memory=False)
        p = p[p.game_id.isin(gi.index) & p.team_abbreviation.isin(KEY)].copy()
        if not len(p):
            continue
        p["team"] = p.team_abbreviation.map(KEY)
        p["minutes"] = pd.to_numeric(p.minutes, errors="coerce").fillna(0)
        num = lambda c: pd.to_numeric(p[c], errors="coerce").fillna(0).astype(int)
        P = pd.DataFrame({"season": season_code(y), "gamecode": p.game_id.astype(int), "player_id": p.athlete_id.astype(str),
                          "player": p.athlete_display_name, "team": p.team, "starter": p.starter.fillna(False).astype(bool).astype(int),
                          "minutes": p.minutes.round(2), "pts": num("points"), "fg3m": num("three_point_field_goals_made"),
                          "fg3a": num("three_point_field_goals_attempted"), "ftm": num("free_throws_made"), "fta": num("free_throws_attempted"),
                          "oreb": num("offensive_rebounds"), "dreb": num("defensive_rebounds"), "ast": num("assists"), "stl": num("steals"),
                          "tov": num("turnovers"), "blk": num("blocks"), "pf": num("fouls"), "fouls_drawn": 0, "plus_minus": num("plus_minus")})
        P["fg2m"] = num("field_goals_made") - P.fg3m
        P["fg2a"] = num("field_goals_attempted") - P.fg3a
        P["pir"] = game_score(P)
        g = gi.loc[P.gamecode]
        P["date"], P["kickoff_utc"], P["match_key"] = g.date.values, g.kickoff_utc.values, g.match_key.values
        P["is_home"] = (P.team.values == g.home.values).astype(int)
        P["opp"] = np.where(P.is_home == 1, g.away.values, g.home.values)
        pgs.append(P)
    PG = pd.concat(pgs, ignore_index=True) if pgs else pd.DataFrame()
    if len(PG):
        cols = ["season", "gamecode", "date", "kickoff_utc", "match_key", "opp", "is_home", "player_id", "player", "team", "starter", "minutes"] + STATS + ["pir", "plus_minus"]
        PG = PG[cols].sort_values(["kickoff_utc", "gamecode", "team", "starter"], ascending=[True, True, True, False])
    PG.to_csv(OUT / "player_games.csv", index=False)

    # upcoming fixtures of the current season
    fx = []
    now = pd.Timestamp(datetime.now(timezone.utc))
    played = set(G.gamecode)
    for gid, s in sched_cur.iterrows():
        if s.status_type_completed is True or gid in played or s.home_abbreviation not in KEY or s.away_abbreviation not in KEY:
            continue
        if int(s.season_type) not in PHASE:
            continue
        when = pd.Timestamp(s.start_date)
        when = when.tz_convert("UTC") if when.tzinfo else when.tz_localize("UTC")
        if when < now - pd.Timedelta(hours=3):
            continue
        h, a = KEY[s.home_abbreviation], KEY[s.away_abbreviation]
        date = f"{when.tz_convert('America/New_York'):%Y-%m-%d}"
        fx.append({"season": season_code(CURRENT), "gamecode": int(gid), "round": 0, "phase": PHASE[int(s.season_type)],
                   "kickoff_utc": when.isoformat(), "date": date, "home": h, "away": a, "match_key": f"{date}_{h}_{a}",
                   "note": s.notes_headline if isinstance(s.notes_headline, str) else "", "neutral": int(bool(s.neutral_site))})
    F = pd.DataFrame(fx, columns=["season", "gamecode", "round", "phase", "kickoff_utc", "date", "home", "away", "match_key", "note", "neutral"])
    F = F.sort_values(["kickoff_utc", "gamecode"]).reset_index(drop=True)
    F.to_csv(OUT / "fixtures.csv", index=False)

    teams = [{"team_key": k, "name": v[0], "short": v[1], "conf": v[2], "current": 1, "aliases": "|".join(dict.fromkeys([v[0], k] + v[3]))}
             for k, v in sorted(INFO.items())]
    pd.DataFrame(teams).to_csv(OUT / "teams.csv", index=False)
    print(f"games: {len(G)} ({', '.join(f'{s}: {n}' for s, n in G.season.value_counts().sort_index().items())}), "
          f"quarters known: {G.home_q1.notna().mean():.0%}, overtime: {G.ot.mean():.1%}, players rows: {len(PG)}, fixtures: {len(F)}")


if __name__ == "__main__":
    main()
