"""Team profiles, KPIs, hit rates and head-to-head for the screener: output/screener_data.json."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from league import L

ROOT = L.root
PROC = ROOT / "data" / "processed"
OUT = ROOT / "output"

COUNTS = ["pts", "fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "ast", "stl", "tov", "blk", "pf", "fouls_drawn"]
TOTAL_LINES = L.total_lines
TEAM_LINES = L.team_lines
H1_LINE = L.h1_total_line

KPI_META = {
    "ortg": ("Offensive rating", "Attack", 1, "Points scored per 100 possessions", 1),
    "adj_off": ("Adjusted offence", "Attack", 1, "Offensive rating adjusted for the defences faced and home court (ratings model)", 1),
    "efg": ("Effective FG%", "Attack", 1, "Field-goal % with threes counted 1.5 times", 1),
    "ts": ("True shooting %", "Attack", 1, "Points per shooting attempt, free throws included", 1),
    "fg3_pct": ("3-point %", "Attack", 1, "Threes made per three attempted", 1),
    "three_rate": ("3-point rate", "Attack", 1, "Share of field-goal attempts that are threes", 0),
    "ftr": ("Free-throw rate", "Attack", 1, "Free throws attempted per field-goal attempt", 1),
    "ft_pct": ("Free-throw %", "Attack", 1, "Free throws made per attempt", 1),
    "drtg": ("Defensive rating", "Defence", 1, "Points allowed per 100 possessions (lower is better)", -1),
    "adj_def": ("Adjusted defence", "Defence", 1, "Defensive rating adjusted for the attacks faced and home court (lower is better)", -1),
    "opp_efg": ("Opponent eFG%", "Defence", 1, "Effective FG% allowed (lower is better)", -1),
    "opp_tov_pct": ("Forced turnover %", "Defence", 1, "Opponent turnovers per 100 possessions", 1),
    "drb_pct": ("Defensive rebound %", "Defence", 1, "Share of opponent misses rebounded", 1),
    "stl": ("Steals", "Defence", 1, "Steals per game", 1),
    "blk": ("Blocks", "Defence", 1, "Blocks per game", 1),
    "pace": ("Pace", "Control", 1, f"Possessions per {L.reg_min} minutes", 0),
    "tov_pct": ("Turnover %", "Control", 1, "Turnovers per 100 possessions (lower is better)", -1),
    "orb_pct": ("Offensive rebound %", "Control", 1, "Share of own misses rebounded", 1),
    "ast_rate": ("Assist rate", "Control", 1, "Assists per made field goal", 1),
    "net": ("Net rating", "Strength", 1, "Offensive minus defensive rating", 1),
    "adj_net": ("Adjusted net rating", "Strength", 1, "Net rating adjusted for schedule and home court", 1),
    "elo": ("Elo", "Strength", 0, "Results-based rating, margin of victory counted", 1),
    "sos": ("Schedule strength", "Strength", 0, "Average Elo of opponents played", 0),
    "close_record": ("Close games", "Clutch", 0, "Win % in games decided by 5 points or fewer, or in overtime", 1),
    "pts_minus_exp": ("Wins vs expected", "Clutch", 1, "Wins minus Pythagorean expected wins (points for and against, exponent 13.9)", 0),
}


def rates(s: pd.Series, p: str = "") -> dict:
    o = "opp_" if p == "" else ""
    fga = s[p + "fg2a"] + s[p + "fg3a"]
    fgm = s[p + "fg2m"] + s[p + "fg3m"]
    d = {
        "efg": (fgm + 0.5 * s[p + "fg3m"]) / max(fga, 1) * 100,
        "ts": s[p + "pts"] / max(2 * (fga + 0.44 * s[p + "fta"]), 1) * 100,
        "fg2_pct": s[p + "fg2m"] / max(s[p + "fg2a"], 1) * 100,
        "fg3_pct": s[p + "fg3m"] / max(s[p + "fg3a"], 1) * 100,
        "ft_pct": s[p + "ftm"] / max(s[p + "fta"], 1) * 100,
        "three_rate": s[p + "fg3a"] / max(fga, 1) * 100,
        "ftr": s[p + "fta"] / max(fga, 1) * 100,
        "tov_pct": s[p + "tov"] / max(s["poss"], 1) * 100,
        "orb_pct": s[p + "oreb"] / max(s[p + "oreb"] + s[o + "dreb"], 1) * 100,
        "ast_rate": s[p + "ast"] / max(fgm, 1) * 100,
        "rtg": s[p + "pts"] / max(s["poss"], 1) * 100,
    }
    return d


def split(df: pd.DataFrame) -> dict:
    n = len(df)
    if n == 0:
        return {"played": 0}
    sm = df[COUNTS + ["opp_" + c for c in COUNTS] + ["poss", "minutes"]].sum()
    f = {c: sm[c] / n for c in COUNTS}
    a = {c: sm["opp_" + c] / n for c in COUNTS}
    f["reb"], a["reb"] = f["oreb"] + f["dreb"], a["oreb"] + a["dreb"]
    rf, ra = rates(sm, ""), rates(sm, "opp_")
    f.update({k: v for k, v in rf.items() if k != "rtg"})
    a.update({k: v for k, v in ra.items() if k != "rtg"})
    w = int(df.won.sum())
    out = {"played": n, "w": w, "l": n - w, "pf": int(df.pts.sum()), "pa": int(df.opp_pts.sum()),
           "ortg": rf["rtg"], "drtg": ra["rtg"], "net": rf["rtg"] - ra["rtg"], "pace": sm["poss"] * L.reg_min / sm["minutes"],
           "margin": (df.pts - df.opp_pts).mean(), "total": (df.pts + df.opp_pts).mean(), "for": f, "against": a}
    if df.q1.notna().all():
        out["h1_for"] = float((df.q1 + df.q2).mean())
        out["h1_against"] = float((df.opp_q1 + df.opp_q2).mean())
        out["q_for"] = [float(df[f"q{i}"].mean()) for i in range(1, 5)]
        out["q_against"] = [float(df[f"opp_q{i}"].mean()) for i in range(1, 5)]
    return out


def hits(df: pd.DataFrame) -> dict:
    n = len(df)
    if n == 0:
        return {"n": 0}
    tot, mar = df.pts + df.opp_pts, df.pts - df.opp_pts
    h = {"n": n, "win": df.won.mean(), "win5": (mar >= 5).mean(), "win10": (mar >= 10).mean(), "lose10": (mar <= -10).mean(),
         "close": (mar.abs() <= 5).mean(), "ot": df.ot.mean()}
    for ln in TOTAL_LINES:
        h[f"tot_o{ln}"] = (tot > ln).mean()
    for ln in TEAM_LINES:
        h[f"pts_o{ln}"] = (df.pts > ln).mean()
        h[f"opp_o{ln}"] = (df.opp_pts > ln).mean()
    if df.q1.notna().all():
        h1, oh1 = df.q1 + df.q2, df.opp_q1 + df.opp_q2
        h["h1_win"] = (h1 > oh1).mean()
        h["h1_win_game_win"] = ((h1 > oh1) & (df.won == 1)).mean()
        h["q1_win"] = (df.q1 > df.opp_q1).mean()
        h[f"h1_tot_o{H1_LINE}"] = ((h1 + oh1) > H1_LINE).mean()
    return {k: (round(float(v), 4) if isinstance(v, (float, np.floating)) else v) for k, v in h.items()}


def rnd(x, d=3):
    if isinstance(x, dict):
        return {k: rnd(v, d) for k, v in x.items()}
    if isinstance(x, list):
        return [rnd(v, d) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if np.isnan(x) else round(float(x), d)
    if isinstance(x, np.integer):
        return int(x)
    return x


def main() -> None:
    G = pd.read_csv(PROC / "games.csv")
    T = pd.read_csv(PROC / "team_games.csv")
    teams = pd.read_csv(PROC / "teams.csv").set_index("team_key")
    rep = json.loads((OUT / "model_report.json").read_text())
    elo = json.loads((OUT / "elo.json").read_text())
    matchup = json.loads((OUT / "matchup.json").read_text())
    P = pd.read_csv(OUT / "predictions.csv") if (OUT / "predictions.csv").stat().st_size > 5 else pd.DataFrame()
    seasons = sorted(G.season.unique())
    cur, prev = seasons[-1], (seasons[-2] if len(seasons) > 1 else None)
    T = T.sort_values("kickoff_utc")
    TC = T[T.season == cur]
    cur_teams = sorted(teams[teams.current == 1].index)

    # Elo after each game, per team
    eh = {h["match_key"]: h for h in elo["history"]}
    T["elo_after"] = [eh[m]["home_elo"] if ih else eh[m]["away_elo"] for m, ih in zip(T.match_key, T.is_home)]
    pre_elo = {}
    for team, d in T.groupby("team"):
        s = d.elo_after.shift(1).fillna(1500)
        for mk, v in zip(d.match_key, s):
            pre_elo[(mk, team)] = v

    out_teams, kpis = {}, {}
    for t in cur_teams:
        d = TC[TC.team == t]
        r = rep["ratings"].get(t, {})
        s = split(d)
        played = len(d)
        k = {}
        if played:
            k.update(ortg=s["ortg"], drtg=s["drtg"], net=s["net"], pace=s["pace"], efg=s["for"]["efg"], ts=s["for"]["ts"],
                     fg3_pct=s["for"]["fg3_pct"], three_rate=s["for"]["three_rate"], ftr=s["for"]["ftr"], ft_pct=s["for"]["ft_pct"],
                     opp_efg=s["against"]["efg"], opp_tov_pct=s["against"]["tov_pct"], drb_pct=100 - s["against"]["orb_pct"],
                     stl=s["for"]["stl"], blk=s["for"]["blk"], tov_pct=s["for"]["tov_pct"], orb_pct=s["for"]["orb_pct"], ast_rate=s["for"]["ast_rate"])
            mar = d.pts - d.opp_pts
            close = d[(mar.abs() <= 5) | (d.ot == 1)]
            k["close_record"] = close.won.mean() * 100 if len(close) else None
            pf, pa = d.pts.sum(), d.opp_pts.sum()
            k["pts_minus_exp"] = d.won.sum() - played * pf ** 13.9 / (pf ** 13.9 + pa ** 13.9)
            k["sos"] = float(np.mean([pre_elo.get((mk, o), 1500) for mk, o in zip(d.match_key, d.opp)]))
        k.update(adj_off=r.get("off"), adj_def=r.get("def"), adj_net=r.get("net"), elo=elo["current"].get(t))
        kpis[t] = k

        log = []
        dd = T[T.team == t].tail(60)
        nets = ((dd.pts - dd.opp_pts) / dd.poss * 100)
        r5 = nets.rolling(5, min_periods=1).mean()
        for (_, g), n5 in zip(dd.iterrows(), r5):
            log.append({"season": g.season, "date": g.date, "round": int(g["round"]), "phase": g.phase, "opp": g.opp, "home": int(g.is_home),
                        "pts": int(g.pts), "opp_pts": int(g.opp_pts), "ot": int(g.ot), "pace": g.pace,
                        "ortg": g.pts / g.poss * 100, "drtg": g.opp_pts / g.poss * 100, "net5": n5, "elo": g.elo_after})
        last5 = d.tail(5)
        form = "".join("W" if w else "L" for w in d.won.tail(5))
        streak = ""
        if played:
            last = d.won.iloc[-1]
            n = int((d.won[::-1].cumprod() if last else (1 - d.won[::-1]).cumprod()).sum())
            streak = f"{'W' if last else 'L'}{n}"
        trend = None
        if played >= 6:
            l5 = split(last5)
            trend = {"net_last5": l5["net"], "net_season": s["net"], "delta": l5["net"] - s["net"]}
        prev_df = T[(T.season == prev) & (T.team == t)] if prev else T.iloc[0:0]
        out_teams[t] = {
            "name": teams.loc[t, "name"], "short": teams.loc[t, "short"], "conf": teams.loc[t, "conf"] if "conf" in teams.columns else None, "aliases": teams.loc[t, "aliases"].split("|"),
            "season": s, "home": split(d[d.is_home == 1]), "away": split(d[d.is_home == 0]), "last5": split(last5), "last10": split(d.tail(10)),
            "prev": split(prev_df[prev_df.phase == "RS"]) if len(prev_df) else {"played": 0},
            "hits": {"season": hits(d), "home": hits(d[d.is_home == 1]), "away": hits(d[d.is_home == 0]), "last10": hits(d.tail(10)),
                     "prev": hits(prev_df)},
            "form": form, "streak": streak, "trend": trend, "elo": elo["current"].get(t), "ratings": r, "kpi": k, "matches": log,
        }

    # KPI ranks among current teams
    for key, (_, _, _, _, better) in KPI_META.items():
        vals = [(t, kpis[t].get(key)) for t in cur_teams if kpis[t].get(key) is not None]
        if better == 0 and key not in ("pace", "sos", "three_rate", "pts_minus_exp"):
            better = 1
        order = sorted(vals, key=lambda x: -x[1] * (better if better else 1))
        for i, (t, _) in enumerate(order):
            out_teams[t].setdefault("kpi_rank", {})[key] = i + 1

    # standings: wins, then head-to-head is not modelled; point difference breaks ties
    # (NBA: win percentage first, since teams have played different numbers of games)
    def standing(t):
        x = out_teams[t]["season"]
        wins = x.get("w", 0) / max(x.get("played", 0), 1) if not L.rounds else x.get("w", 0)
        return (-wins, -(x.get("pf", 0) - x.get("pa", 0)))
    order = sorted(cur_teams, key=standing)

    # head to head (all seasons in the data): score, both box scores, top players
    PG = pd.read_csv(PROC / "player_games.csv") if (PROC / "player_games.csv").exists() else pd.DataFrame()
    top = {}
    if len(PG):
        for (mk, team), d in PG[PG.minutes > 0].groupby(["match_key", "team"]):
            d = d.assign(reb=d.oreb + d.dreb).sort_values(["pts", "pir"], ascending=False).head(4)
            top[(mk, team)] = [[r.player_id, r.player, int(r.pts), int(r.reb), int(r.ast), int(r.pir), round(float(r.minutes))] for r in d.itertuples()]
    TB = T.set_index(["match_key", "team"])

    def box(mk, team):
        r = TB.loc[(mk, team)]
        fga = r.fg2a + r.fg3a
        return {"pts": int(r.pts), "efg": round((r.fg2m + 1.5 * r.fg3m) / max(fga, 1) * 100, 1), "fg2": f"{int(r.fg2m)}/{int(r.fg2a)}", "fg3": f"{int(r.fg3m)}/{int(r.fg3a)}",
                "ft": f"{int(r.ftm)}/{int(r.fta)}", "reb": int(r.oreb + r.dreb), "oreb": int(r.oreb), "ast": int(r.ast), "tov": int(r.tov), "stl": int(r.stl),
                "blk": int(r.blk), "pf": int(r.pf), "ortg": round(r.pts / r.poss * 100, 1), "q": [None if pd.isna(r[f"q{i}"]) else int(r[f"q{i}"]) for i in range(1, 5)],
                "top": top.get((mk, team), [])}
    h2h = {}
    curset = set(cur_teams)
    for g in G.itertuples():
        if g.home not in curset or g.away not in curset:
            continue
        key = "|".join(sorted([g.home, g.away]))
        h2h.setdefault(key, []).append({"date": g.date, "season": g.season, "phase": g.phase, "home": g.home, "away": g.away, "hp": int(g.home_pts), "ap": int(g.away_pts),
                                        "ot": int(g.ot), "pace": round(g.pace, 1), "hb": box(g.match_key, g.home), "ab": box(g.match_key, g.away)})

    # players: current-season averages, last 5, previous season, game log and record against each opponent
    players = {}
    if len(PG):
        PG["reb"] = PG.oreb + PG.dreb
        played = PG[PG.minutes > 0]
        cur_pg = played[played.season == cur]
        last_team = PG[PG.season == cur].sort_values("kickoff_utc").groupby("player_id").team.last()

        def avg(d):
            n = len(d)
            if not n:
                return None
            sm = d[["minutes", "pts", "reb", "oreb", "ast", "stl", "blk", "tov", "pf", "fouls_drawn", "pir", "plus_minus", "fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta"]].sum()
            fga = sm.fg2a + sm.fg3a
            return {"gp": n, "min": sm.minutes / n, "pts": sm.pts / n, "reb": sm.reb / n, "oreb": sm.oreb / n, "ast": sm.ast / n, "stl": sm.stl / n,
                    "blk": sm.blk / n, "tov": sm.tov / n, "pf": sm.pf / n, "fd": sm.fouls_drawn / n, "pir": sm.pir / n, "pm": sm.plus_minus / n,
                    "fg3m": sm.fg3m / n, "fg3a": sm.fg3a / n, "fta": sm.fta / n,
                    "fg2_pct": sm.fg2m / sm.fg2a * 100 if sm.fg2a else None, "fg3_pct": sm.fg3m / sm.fg3a * 100 if sm.fg3a else None,
                    "ft_pct": sm.ftm / sm.fta * 100 if sm.fta else None,
                    "ts": sm.pts / (2 * (fga + 0.44 * sm.fta)) * 100 if fga + sm.fta else None}
        for pid, d in cur_pg.groupby("player_id"):
            team = last_team.get(pid)
            if team not in cur_teams:
                continue
            d = d.sort_values("kickoff_utc")
            mine = PG[(PG.player_id == pid)].sort_values("kickoff_utc")
            dprev = played[(played.player_id == pid) & (played.season == prev)] if prev else played.iloc[0:0]
            vs = {}
            for opp, x in played[played.player_id == pid].groupby("opp"):
                vs[opp] = [len(x), x.pts.mean(), x.reb.mean(), x.ast.mean(), x.pir.mean()]
            players[pid] = {
                "name": d.player.iloc[-1], "team": team, "starts": int(d.starter.sum()), "team_games": int((T[(T.season == cur) & (T.team == team)]).shape[0]),
                "season": avg(d), "last5": avg(d.tail(5)), "prev": avg(dprev),
                # date, opp, home, min, pts, reb, ast, stl, blk, tov, fg3m, fg3a, ftm, fta, pir, +/-, started
                "log": [[r.date, r.opp, int(r.is_home), round(float(r.minutes), 1), int(r.pts), int(r.reb), int(r.ast), int(r.stl), int(r.blk), int(r.tov),
                         int(r.fg3m), int(r.fg3a), int(r.ftm), int(r.fta), int(r.pir), int(r.plus_minus), int(r.starter)] for r in mine[mine.season == cur].itertuples()],
                "vs": vs,
            }

    # league averages (current season, per team-game)
    lg = split(TC.assign()) if len(TC) else {}
    league = {"pts": lg["for"]["pts"] if lg else None, "pace": lg.get("pace"), "ortg": lg.get("ortg"), "total": lg.get("total"),
              "home_win": float((G[G.season == cur].home_pts > G[G.season == cur].away_pts).mean()),
              "home_margin": float((G[G.season == cur].home_pts - G[G.season == cur].away_pts).mean()),
              "ot_rate": float(G[G.season == cur].ot.mean()), "for": lg.get("for"), "kpi": {k: float(np.nanmean([kpis[t].get(k) if kpis[t].get(k) is not None else np.nan for t in cur_teams])) for k in KPI_META}}

    fixtures = []
    if len(P) and not L.rounds:  # NBA: the next three weeks (the full schedule is ~1,000 games)
        k = pd.to_datetime(P.kickoff_utc, utc=True)
        P = P[k < k.min() + pd.Timedelta(days=21)]
    if len(P):
        for _, p in P.iterrows():
            fixtures.append({c: (None if pd.isna(v) else v) for c, v in p.items()
                             if not c.startswith("p_") or c in ("p_home_win", "p_away_win", "p_overtime")})

    cfg = {"key": L.key, "name": L.name, "reg_min": L.reg_min, "team_word": L.team_word, "eff_label": L.eff_label, "eff_help": L.eff_help,
           "rounds": L.rounds, "conferences": L.conferences, "source_html": L.source_html}
    src = (ROOT / "data" / "raw" / "SOURCE").read_text().strip() if (ROOT / "data" / "raw" / "SOURCE").exists() else "official"
    data = {
        "league": L.name, "cfg": cfg, "season": cur, "season_label": f"{cur[1:5]}/{str(int(cur[1:5]) + 1)[2:]}",
        "prev_label": f"{prev[1:5]}/{str(int(prev[1:5]) + 1)[2:]}" if prev else None,
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "last_game": str(G.date.max()),
        "games_this_season": int((G.season == cur).sum()), "rounds_played": int(G[(G.season == cur) & (G.phase == "RS")]["round"].max() or 0) if L.rounds else 0,
        "source": src, "has_quarters": bool(TC.q1.notna().all() and len(TC)),
        "order": order, "teams": out_teams, "kpi_meta": {k: {"label": v[0], "group": v[1], "dp": v[2], "help": v[3], "better": v[4]} for k, v in KPI_META.items()},
        "league_avg": league, "fixtures": fixtures, "matchup": matchup, "h2h": h2h, "model": rep, "players": players,
        "lines": {"total": TOTAL_LINES, "team": TEAM_LINES, "h1_total": H1_LINE},
    }
    (OUT / "screener_data.json").write_text(json.dumps(rnd(data), separators=(",", ":")))
    print(f"screener_data.json: {(OUT / 'screener_data.json').stat().st_size // 1024} KB, {len(cur_teams)} teams, {len(fixtures)} fixtures, {len(players)} players")


if __name__ == "__main__":
    main()
