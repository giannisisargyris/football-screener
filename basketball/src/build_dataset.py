"""Turn raw EuroLeague data into clean tables in data/processed/.

games.csv        one row per finished game (scores, quarters where known, overtime flag)
team_games.csv   one row per team per game: box score, the opponent's box score, possessions
fixtures.csv     upcoming games of the current season
teams.csv        team_key (official club code), name, short label, aliases for bookmaker mapping

Keys: team_key = official club code (e.g. OLY); match_key = <YYYY-MM-DD UTC>_<home>_<away>.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from fetch_data import CURRENT, RAW, SEASONS
from teams import info

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "processed"
LOCAL_TZ = "Europe/Madrid"  # EuroLeague publishes tip-off times in Central European Time

STAT_MAP = {
    "Points": "pts", "FieldGoalsMade2": "fg2m", "FieldGoalsAttempted2": "fg2a",
    "FieldGoalsMade3": "fg3m", "FieldGoalsAttempted3": "fg3a", "FreeThrowsMade": "ftm",
    "FreeThrowsAttempted": "fta", "OffensiveRebounds": "oreb", "DefensiveRebounds": "dreb",
    "Assistances": "ast", "Steals": "stl", "Turnovers": "tov", "BlocksFavour": "blk",
    "FoulsCommited": "pf", "FoulsReceived": "fouls_drawn",
}
STATS = list(STAT_MAP.values())


def to_int(v) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0


def minutes(v) -> float:
    s = str(v or "")
    if ":" not in s:
        return 0.0
    m, sec = s.split(":", 1)
    return to_int(m) + to_int(sec) / 60


def to_utc(local: str) -> pd.Timestamp | None:
    t = pd.to_datetime(local, errors="coerce", dayfirst=False)
    if pd.isna(t):
        return None
    if t.tzinfo is None:
        t = t.tz_localize(LOCAL_TZ, ambiguous="NaT", nonexistent="shift_forward")
    return t.tz_convert("UTC")


PSTATS = {**STAT_MAP, "Valuation": "pir", "Plusminus": "plus_minus"}


def clean_name(n: str) -> str:
    """'CANCAR, VLATKO' -> 'Vlatko Cancar'."""
    n = str(n or "").strip()
    if "," in n:
        last, first = n.split(",", 1)
        n = f"{first.strip()} {last.strip()}"
    cap = lambda w: "-".join(x.capitalize() for x in w.split("-")) if w.isupper() or w.islower() else w
    return " ".join(cap(w) for w in n.split())


def parse_official(season: str, sched: dict[int, dict]) -> list[dict]:
    rows = []
    for f in sorted((RAW / season / "games").glob("*.json"), key=lambda p: int(p.stem)):
        j = json.loads(f.read_text())
        h, box = j["header"], j["box"]
        code = int(f.stem)
        s = sched.get(code, {})
        codes = (h["CodeTeamA"].strip(), h["CodeTeamB"].strip())
        names = (str(h.get("TeamA", "")).strip(), str(h.get("TeamB", "")).strip())
        day = pd.to_datetime(h.get("Date"), dayfirst=True, errors="coerce")
        when = to_utc(s.get("utc") or s.get("date") or (f"{day:%Y-%m-%d} {h.get('Hour', '20:00')}" if not pd.isna(day) else ""))
        teams, players = [], []
        for i, tb in enumerate(box["Stats"][:2]):
            for pl in tb.get("PlayersStats") or []:
                pid = str(pl.get("Player_ID", "")).strip()
                if not pid:
                    continue
                players.append({"player_id": pid, "player": clean_name(pl.get("Player")), "team": codes[i], "starter": to_int(pl.get("IsStarter")),
                                "minutes": round(minutes(pl.get("Minutes")), 2), **{c: to_int(pl.get(k)) for k, c in PSTATS.items()}})
            tot = tb.get("totr") or {}
            st = {c: to_int(tot.get(k)) for k, c in STAT_MAP.items()}
            st["minutes"] = minutes(tot.get("Minutes")) / 5 or None
            teams.append(st)
        quarters = {}
        for q in box.get("ByQuarter") or []:
            team = str(q.get("Team", "")).strip()
            vals = [to_int(q.get(f"Quarter{n}")) for n in range(1, 5)]
            extra = sum(to_int(v) for k, v in q.items() if k.lower().startswith("extra") and v is not None)
            quarters[team] = vals + [extra]
        qa = quarters.get(names[0]) or (list(quarters.values())[0] if len(quarters) == 2 else None)
        qb = quarters.get(names[1]) or (list(quarters.values())[1] if len(quarters) == 2 else None)
        rows.append({
            "season": season, "gamecode": code, "round": to_int(h.get("Round")) or s.get("round", 0),
            "phase": str(h.get("Phase") or s.get("phase") or "").upper(),
            "kickoff_utc": when, "home": codes[0], "away": codes[1], "home_name": names[0], "away_name": names[1],
            "home_pts": to_int(h.get("ScoreA")), "away_pts": to_int(h.get("ScoreB")),
            "h": teams[0], "a": teams[1], "hq": qa, "aq": qb, "players": players,
        })
    return rows


def parse_mirror(db: Path, have: set[tuple[str, int]]) -> list[dict]:
    con = sqlite3.connect(db)
    g = pd.read_sql("select * from fact_game", con)
    tg = pd.read_sql("select * from fact_team_game", con).set_index(["game_id", "team_code"])
    pm = pd.read_sql("select p.game_id, p.team_code, sum(p.minutes) as m from fact_player_game p group by 1, 2", con) \
        if "team_code" in [r[1] for r in con.execute("pragma table_info(fact_player_game)")] else None
    pm = pm.set_index(["game_id", "team_code"])["m"] if pm is not None else None
    names = dict(con.execute("select team_code, team_name from dim_team").fetchall())
    pnames = dict(con.execute("select player_id, player_name from dim_player").fetchall())
    pg = pd.read_sql("select * from fact_player_game", con)
    pg_by_game = {k: d for k, d in pg.groupby("game_id")}
    rows = []
    for r in g.itertuples():
        if (r.season_code, r.gamecode) in have:
            continue
        sides = []
        for code in (r.home_team, r.away_team):
            t = tg.loc[(r.game_id, code)]
            st = {c: int(t[c]) for c in STATS}
            m = pm.get((r.game_id, code)) if pm is not None else None
            st["minutes"] = round(m / 5 / 5) * 5 if m else None  # 40, 45, 50 ...
            sides.append(st)
        rows.append({
            "season": r.season_code, "gamecode": int(r.gamecode), "round": int(r.round), "phase": r.phase.upper(),
            "kickoff_utc": to_utc(f"{r.game_date} 20:00"), "home": r.home_team, "away": r.away_team,
            "home_name": names.get(r.home_team, r.home_team), "away_name": names.get(r.away_team, r.away_team),
            "home_pts": int(r.home_pts), "away_pts": int(r.away_pts), "h": sides[0], "a": sides[1], "hq": None, "aq": None,
            "players": [{"player_id": x.player_id, "player": clean_name(pnames.get(x.player_id, x.player_id)), "team": x.team_code,
                         "starter": int(x.is_starter), "minutes": float(x.minutes), **{c: int(getattr(x, c)) for c in STATS + ["pir", "plus_minus"]}}
                        for x in pg_by_game.get(r.game_id, pd.DataFrame()).itertuples()],
        })
    return rows


def poss(t: dict, o: dict) -> float:
    """Possessions, the standard box-score estimate, using the opponent's defensive rebounds."""
    return t["fg2a"] + t["fg3a"] + 0.44 * t["fta"] - t["oreb"] + t["tov"]


def phase_label(p: str) -> str:
    p = p.upper()
    if p.startswith("RS") or "REGULAR" in p:
        return "RS"
    if "PI" == p or "PLAY-IN" in p or "PLAYIN" in p:
        return "PI"
    if p.startswith("PO") or "PLAYOFF" in p:
        return "PO"
    if p.startswith("FF") or "FINAL" in p:
        return "FF"
    return p[:2] or "RS"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows, sched_all = [], {}
    for season in SEASONS:
        sf = RAW / season / "schedule.json"
        sched = {g["gamecode"]: g for g in json.loads(sf.read_text())} if sf.exists() else {}
        sched_all[season] = sched
        if (RAW / season / "games").exists():
            rows += parse_official(season, sched)
    have = {(r["season"], r["gamecode"]) for r in rows}
    if (RAW / "mirror.db").exists() and (RAW / "SOURCE").read_text().strip() == "mirror":
        rows += parse_mirror(RAW / "mirror.db", have)
    if not rows:
        raise SystemExit("No games found: run fetch_data.py first")

    games, tgs, names, pgs = [], [], {}, []
    for r in rows:
        h, a = r["h"], r["a"]
        names[r["home"]] = r["home_name"]
        names[r["away"]] = r["away_name"]
        mins = h.get("minutes") or a.get("minutes")
        mins = round(mins / 5) * 5 if mins else None
        if not mins or mins < 40:
            mins = 45 if (r["hq"] and r["aq"] and r["hq"][4] + r["aq"][4] > 0) else 40
        mins = float(mins)
        p = (poss(h, a) + poss(a, h)) / 2
        day = r["kickoff_utc"]
        g = {
            "season": r["season"], "gamecode": r["gamecode"], "round": r["round"], "phase": phase_label(r["phase"]),
            "kickoff_utc": day.isoformat() if day is not None else "", "date": f"{day:%Y-%m-%d}" if day is not None else "",
            "home": r["home"], "away": r["away"], "home_pts": r["home_pts"], "away_pts": r["away_pts"],
            "minutes": mins, "ot": int(mins > 40.5), "poss": round(p, 2), "pace": round(p * 40 / mins, 2),
        }
        for side, q in (("home", r["hq"]), ("away", r["aq"])):
            for i in range(4):
                g[f"{side}_q{i + 1}"] = q[i] if q else np.nan
        g["match_key"] = f"{g['date']}_{g['home']}_{g['away']}"
        games.append(g)
        for pl in r.get("players") or []:
            pgs.append({"season": g["season"], "gamecode": g["gamecode"], "date": g["date"], "kickoff_utc": g["kickoff_utc"], "match_key": g["match_key"],
                        "opp": r["away"] if pl["team"] == r["home"] else r["home"], "is_home": int(pl["team"] == r["home"]), **pl})
        for is_home, t, o, team, opp in ((1, h, a, r["home"], r["away"]), (0, a, h, r["away"], r["home"])):
            row = {k: g[k] for k in ("season", "gamecode", "round", "phase", "kickoff_utc", "date", "minutes", "ot", "poss", "pace", "match_key")}
            row.update(team=team, opp=opp, is_home=is_home)
            row.update({c: t[c] for c in STATS})
            row.update({"opp_" + c: o[c] for c in STATS})
            q = r["hq"] if is_home else r["aq"]
            oq = r["aq"] if is_home else r["hq"]
            for i in range(4):
                row[f"q{i + 1}"] = q[i] if q else np.nan
                row[f"opp_q{i + 1}"] = oq[i] if oq else np.nan
            row["won"] = int(t["pts"] > o["pts"])
            tgs.append(row)

    G = pd.DataFrame(games).sort_values(["kickoff_utc", "season", "gamecode"]).reset_index(drop=True)
    T = pd.DataFrame(tgs).sort_values(["kickoff_utc", "season", "gamecode", "is_home"], ascending=[True, True, True, False]).reset_index(drop=True)
    G.to_csv(OUT / "games.csv", index=False)
    T.to_csv(OUT / "team_games.csv", index=False)
    PG = pd.DataFrame(pgs)
    if len(PG):
        PG = PG.sort_values(["kickoff_utc", "gamecode", "team", "starter"], ascending=[True, True, True, False])
    PG.to_csv(OUT / "player_games.csv", index=False)

    # upcoming fixtures of the current season, from the official schedule
    fx = []
    played = set(zip(G.season, G.gamecode))
    now = pd.Timestamp(datetime.now(timezone.utc))
    for code, s in sched_all.get(CURRENT, {}).items():
        if s.get("played") or (CURRENT, code) in played:
            continue
        when = to_utc(s.get("utc") or s.get("date") or "")
        if when is None or when < now - pd.Timedelta(hours=3):
            continue
        names.setdefault(s["home"], s.get("home_name", ""))
        names.setdefault(s["away"], s.get("away_name", ""))
        fx.append({"season": CURRENT, "gamecode": code, "round": s.get("round"), "phase": phase_label(s.get("phase", "")),
                   "kickoff_utc": when.isoformat(), "date": f"{when:%Y-%m-%d}", "home": s["home"], "away": s["away"],
                   "match_key": f"{when:%Y-%m-%d}_{s['home']}_{s['away']}"})
    F = pd.DataFrame(fx, columns=["season", "gamecode", "round", "phase", "kickoff_utc", "date", "home", "away", "match_key"])
    F = F.sort_values(["kickoff_utc", "gamecode"]).reset_index(drop=True)
    F.to_csv(OUT / "fixtures.csv", index=False)

    cur = set(G[G.season == CURRENT][["home", "away"]].values.ravel()) | set(F[["home", "away"]].values.ravel())
    teams = []
    for code in sorted(names):
        name, short, aliases = info(code, names.get(code, ""))
        teams.append({"team_key": code, "name": name, "short": short, "current": int(code in cur), "aliases": "|".join(dict.fromkeys(aliases))})
    pd.DataFrame(teams).to_csv(OUT / "teams.csv", index=False)
    src = (RAW / "SOURCE").read_text().strip() if (RAW / "SOURCE").exists() else "?"
    print(f"games: {len(G)} ({', '.join(f'{s}: {n}' for s, n in G.season.value_counts().sort_index().items())}), "
          f"fixtures: {len(F)}, teams this season: {len(cur)}, source: {src}")


if __name__ == "__main__":
    main()
