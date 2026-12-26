"""Build per-team profiles, KPIs, form series and head-to-head records, and bundle
everything the screener needs into output/screener_data.json
(plus output/team_profiles.csv and output/team_kpis.csv)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps

from correlations import correlations

ROOT = Path(__file__).resolve().parents[1]
PROC, OUT = ROOT / "data" / "processed", ROOT / "output"
CURRENT_SEASON = "2026-2027"
STATS = ["goals", "xg", "possession", "shots", "shots_on_target", "corners", "fouls", "yellow_cards",
         "red_cards", "tackles_won", "interceptions", "passes", "pass_accuracy", "big_chances",
         "touches_opp_box", "offsides", "saves", "recoveries", "final_third_passes", "chances_created"]
H2H_STATS = ["goals", "xg", "possession", "shots_on_target", "corners", "fouls", "yellow_cards", "tackles_won", "passes"]

# KPI key -> (label, group, higher_is_better, decimals, explanation)
KPI_META = {
    "shots": ("Shots per match", "Attack", True, 1, "All shots taken"),
    "sot_pm": ("Shots on target per match", "Attack", True, 2, "Shots that hit the target"),
    "xg": ("xG per match", "Attack", True, 2, "Expected goals from the chances a team creates"),
    "g_minus_xg": ("Goals minus xG", "Attack", True, 1, "Season total. Positive means finishing above the chances' quality"),
    "xg_per_shot": ("xG per shot", "Attack", True, 3, "Average chance quality per shot"),
    "shot_conversion": ("Shot conversion", "Attack", True, 1, "Goals per shot, %"),
    "sot_pct": ("Shots on target %", "Attack", True, 1, "Share of shots that hit the target"),
    "big_chances": ("Big chances per match", "Attack", True, 2, "Chances a player is expected to score"),
    "big_chance_conv": ("Big chance conversion", "Attack", True, 1, "Big chances scored, %"),
    "shots_against": ("Shots against per match", "Defence", False, 1, "Shots the opponents took"),
    "sot_against": ("Shots on target against", "Defence", False, 2, "Opponent shots on target per match"),
    "xga": ("xG against per match", "Defence", False, 2, "Expected goals conceded"),
    "ga_minus_xga": ("Goals minus xG against", "Defence", False, 1, "Season total. Negative means conceding fewer than the chances suggest"),
    "goals_prevented": ("Keeper goals prevented", "Defence", True, 1, "Season total: xG on target faced minus goals conceded"),
    "clean_sheet_pct": ("Clean sheet %", "Defence", True, 0, "Matches without conceding"),
    "ppda": ("PPDA (approx.)", "Pressing", False, 1, "Opponent passes in their own half per tackle won, interception or foul. Lower means more pressing"),
    "recoveries": ("Ball recoveries per match", "Pressing", True, 1, "Loose balls won back, summed from player data"),
    "field_tilt": ("Field tilt %", "Pressing", True, 1, "Share of both teams' passes in the opponent half that this team made"),
    "possession": ("Possession %", "Control", True, 1, "Average share of the ball"),
    "pass_accuracy": ("Pass accuracy %", "Control", True, 1, "Completed passes, %"),
    "final_third_passes": ("Final-third passes per match", "Control", True, 1, "Passes into or within the final third"),
    "chances_created": ("Chances created per match", "Control", True, 1, "Key passes leading to a shot"),
    "xpts": ("Expected points", "Luck & schedule", True, 1, "Points a team would expect from its xG and xG against"),
    "pts_minus_xpts": ("Points minus xPts", "Luck & schedule", True, 1, "Positive means more points than performances suggest"),
    "adj_gd": ("Opponent-adjusted goal diff", "Luck & schedule", True, 2, "Goal difference per match after allowing for how good each opponent was"),
    "adj_xgd": ("Opponent-adjusted xG diff", "Luck & schedule", True, 2, "xG difference per match after allowing for how good each opponent was"),
    "sos_played": ("Schedule played (avg opp Elo)", "Luck & schedule", False, 0, "Average Elo of opponents faced. Higher means a harder schedule so far"),
    "sos_next5": ("Next 5 fixtures (avg opp Elo)", "Luck & schedule", False, 0, "Average Elo of the next five opponents. Higher means harder"),
    "fouls": ("Fouls per match", "Discipline", False, 1, "Fouls committed"),
    "cards": ("Cards per match", "Discipline", False, 2, "Yellow plus red cards"),
    "was_fouled": ("Fouls won per match", "Discipline", True, 1, "Fouls suffered, summed from player data"),
    # European competitions (goals only), plus each club's domestic league record
    "goals_pm": ("Goals per match", "Attack", True, 2, "Goals scored per match"),
    "conceded_pm": ("Goals conceded per match", "Defence", False, 2, "Goals let in per match"),
    "dom_ppg": ("Domestic points per match", "Domestic league", True, 2, "Points per match in the club's own league this season"),
    "dom_gd": ("Domestic goal diff per match", "Domestic league", True, 2, "Goal difference per match in the club's own league this season"),
}
HIT_RATES = {
    "win": "Win", "o15": "Over 1.5 goals", "o25": "Over 2.5 goals", "o35": "Over 3.5 goals", "btts": "Both teams score",
    "scored": "Team scores", "clean": "Clean sheet", "c10": "10+ corners", "team_c5": "Team 5+ corners",
    "cards4": "4+ cards", "team_cards2": "Team 2+ cards", "ht_goal": "Goal before half-time", "c1h5": "5+ first-half corners",
}
BUCKETS = ["1-15", "16-30", "31-45+", "46-60", "61-75", "76-90+"]


def r(x, n=2):
    return None if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))) else round(float(x), n)


def hit_flags(df: pd.DataFrame) -> pd.DataFrame:
    tg = df.goals + df.opp_goals
    cards = df.yellow_cards + df.red_cards
    opp_cards = df.opp_yellow_cards + df.opp_red_cards
    return pd.DataFrame({
        "win": df.goals > df.opp_goals, "o15": tg > 1.5, "o25": tg > 2.5, "o35": tg > 3.5,
        "btts": (df.goals > 0) & (df.opp_goals > 0), "scored": df.goals > 0, "clean": df.opp_goals == 0,
        "c10": ((df.corners + df.opp_corners) >= 10).where(df.corners.notna() & df.opp_corners.notna()),
        "team_c5": (df.corners >= 5).where(df.corners.notna()),
        "cards4": ((cards + opp_cards) >= 4).where(cards.notna() & opp_cards.notna()), "team_cards2": (cards >= 2).where(cards.notna()),
        "ht_goal": ((df.goals_1h + df.opp_goals_1h) > 0).where(df.goals_1h.notna()).fillna(ht_from_minutes(df)),
        "c1h5": ((df.corners_1h + df.opp_corners_1h) >= 5).where(df.corners_1h.notna()),
    })


def ht_from_minutes(df: pd.DataFrame) -> pd.Series:
    """Goal before half-time from goal minutes, for matches without half-time scores (both teams together)."""
    def first_half(txt, total):
        if total == 0:
            return False
        if not isinstance(txt, str) or not txt.strip():
            return np.nan
        mins = [m.strip() for m in txt.split(",") if m.strip()]
        return any(m.startswith("45+") or (m.split("+")[0].isdigit() and int(m.split("+")[0]) <= 45) for m in mins)
    if "goal_minutes" not in df:
        return pd.Series(np.nan, index=df.index)
    return pd.Series([first_half(t, g) for t, g in zip(df.goal_minutes, df.goals + df.opp_goals)], index=df.index, dtype="object")


def agg(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"played": 0}
    d = {"played": int(len(df)), "w": int((df.result == "W").sum()), "d": int((df.result == "D").sum()),
         "l": int((df.result == "L").sum()), "points": int(df.points.sum()),
         "gf": int(df.goals.sum()), "ga": int(df.opp_goals.sum()),
         "clean_sheets": int((df.opp_goals == 0).sum()), "btts": int(((df.goals > 0) & (df.opp_goals > 0)).sum())}
    d["for"] = {s: r(df[s].mean()) for s in STATS}
    d["against"] = {s: r(df[f"opp_{s}"].mean()) for s in STATS}
    d["rates"] = {k: r(v.astype(float).mean(), 3) for k, v in hit_flags(df).items()}
    return d


def timing(d: pd.DataFrame) -> dict | None:
    """Goals and corners by half (for/against per match) and goals by 15-minute period in a team's matches."""
    if d.empty or (d.goals_1h.isna().all() and d.goal_minutes.isna().all()):
        return None
    h = d[d.goals_1h.notna()]
    out = {"matches": int(len(h)),
           "goals_1h": r(h.goals_1h.mean()), "goals_2h": r(h.goals_2h.mean()),
           "conceded_1h": r(h.opp_goals_1h.mean()), "conceded_2h": r(h.opp_goals_2h.mean())} if len(h) else {"matches": 0}
    c = d[d.corners_1h.notna()]
    if len(c):
        out.update({"corners_1h": r(c.corners_1h.mean()), "corners_2h": r(c.corners_2h.mean()),
                    "corners_ag_1h": r(c.opp_corners_1h.mean()), "corners_ag_2h": r(c.opp_corners_2h.mean())})
    gm = d[d.goal_minutes.notna() | ((d.goals + d.opp_goals) == 0)]
    if len(gm):
        counts = [0] * 6
        for txt in gm.goal_minutes.dropna():
            for m in str(txt).split(","):
                try:
                    v = int(float(m))
                except ValueError:
                    continue
                counts[0 if v <= 15 else 1 if v <= 30 else 2 if v <= 45 else 3 if v <= 60 else 4 if v <= 75 else 5] += 1
        out["goal_buckets"] = {"labels": BUCKETS, "per_match": [r(x / len(gm), 3) for x in counts], "matches": int(len(gm))}
    return out


def xpts(xg: float, xga: float) -> float:
    k = np.arange(11)
    j = np.outer(sps.poisson.pmf(k, xg), sps.poisson.pmf(k, xga))
    return 3 * np.tril(j, -1).sum() + np.trace(j)


def kpis(d: pd.DataFrame, opp_avgs: pd.DataFrame, league: dict, next5: float | None, dom: dict | None = None) -> dict:
    if d.empty:
        return {}
    s = lambda c: float(d[c].sum(min_count=1))
    defensive = s("tackles_won") + s("interceptions") + s("fouls")
    oh = d.merge(opp_avgs, left_on="opponent", right_index=True, how="left")
    adj_xg = (oh.xg - (oh.avg_xga - league["xg"])).mean() if league["xg"] is not None else np.nan
    adj_xga = (oh.opp_xg - (oh.avg_xg - league["xg"])).mean() if league["xg"] is not None else np.nan
    adj_g = (oh.goals - (oh.avg_ga - league["goals"])).mean()
    adj_ga = (oh.opp_goals - (oh.avg_gf - league["goals"])).mean()
    xp = sum(xpts(a, b) for a, b in zip(d.xg, d.opp_xg))
    k = {
        "shots": d.shots.mean(), "sot_pm": d.shots_on_target.mean(), "shots_against": d.opp_shots.mean(),
        "sot_against": d.opp_shots_on_target.mean(), "adj_gd": adj_g - adj_ga,
        "xg": d.xg.mean(), "g_minus_xg": s("goals") - s("xg"), "xg_per_shot": s("xg") / max(s("shots"), 1),
        "shot_conversion": 100 * s("goals") / max(s("shots"), 1), "sot_pct": 100 * s("shots_on_target") / max(s("shots"), 1),
        "big_chances": d.big_chances.mean(),
        "big_chance_conv": 100 * (s("big_chances") - s("big_chances_missed")) / s("big_chances") if s("big_chances") else None,
        "xga": d.opp_xg.mean(), "ga_minus_xga": s("opp_goals") - s("opp_xg"),
        "goals_prevented": s("opp_xgot") - s("opp_goals"), "clean_sheet_pct": 100 * (d.opp_goals == 0).mean(),
        "ppda": s("opp_own_half_passes") / defensive if defensive else None,
        "recoveries": d.recoveries.mean(), "field_tilt": 100 * s("opp_half_passes") / max(s("opp_half_passes") + s("opp_opp_half_passes"), 1),
        "possession": d.possession.mean(), "pass_accuracy": d.pass_accuracy.mean(),
        "final_third_passes": d.final_third_passes.mean(), "chances_created": d.chances_created.mean(),
        "xpts": xp, "pts_minus_xpts": s("points") - xp, "adj_xgd": adj_xg - adj_xga,
        "sos_played": d.opp_elo_pre.mean(), "sos_next5": next5,
        "fouls": d.fouls.mean(), "cards": (d.yellow_cards + d.red_cards).mean(), "was_fouled": d.was_fouled.mean(),
    }
    if d.shots.isna().all():  # goals-only competitions
        k.update({"goals_pm": d.goals.mean(), "conceded_pm": d.opp_goals.mean()})
    if dom:
        k.update({"dom_ppg": dom["ppg"], "dom_gd": (dom["gf"] - dom["ga"]) / max(dom["played"], 1)})
    return {key: r(v, KPI_META[key][3] + 1) for key, v in k.items()}


LEAGUE_NAMES = {"epl": "Premier League", "championship": "Championship", "laliga": "La Liga", "bundesliga": "Bundesliga", "seriea": "Serie A", "ligue1": "Ligue 1",
                "ucl": "Champions League", "uel": "Europa League", "uecl": "Conference League"}
EUROPE = ("ucl", "uel", "uecl")
SOURCES = {
    "epl": [["FPL Core Insights", "https://github.com/olbauday/FPL-Core-Insights"], ["open-matchday (goal times, corners by half)", "https://github.com/oladeeayo/open-matchday"]],
    "other": [["open-matchday", "https://github.com/oladeeayo/open-matchday"], ["Club-Football-Match-Data (football-data.co.uk)", "https://github.com/xgabora/Club-Football-Match-Data"]],
    "europe": [["open-matchday (European and domestic results)", "https://github.com/oladeeayo/open-matchday"]],
}


def add_epl_timing(long: pd.DataFrame) -> pd.DataFrame:
    f = PROC / "epl_timing.csv"
    if not f.exists():
        return long
    t = pd.read_csv(f)
    rows = []
    for side, opp in (("home", "away"), ("away", "home")):
        rows.append(pd.DataFrame({
            "date": t.date, "team": t[f"{side}_key"], "opponent": t[f"{opp}_key"],
            "goals_1h": t[f"ht_{side}"], "opp_goals_1h": t[f"ht_{opp}"],
            "corners_1h": t[f"{side}_corners_1h"], "opp_corners_1h": t[f"{opp}_corners_1h"],
            "corners_2h": t[f"{side}_corners_2h"], "opp_corners_2h": t[f"{opp}_corners_2h"],
            "goal_minutes": t.goal_minutes}))
    tl = pd.concat(rows, ignore_index=True)
    long = long.assign(date=long.kickoff_time.dt.strftime("%Y-%m-%d")).merge(tl, on=["date", "team", "opponent"], how="left")
    long["goals_2h"], long["opp_goals_2h"] = long.goals - long.goals_1h, long.opp_goals - long.opp_goals_1h
    return long


def main(league: str = "epl") -> None:
    global PROC, OUT
    if league != "epl":
        PROC, OUT = PROC / league, OUT / league
    long = pd.read_csv(PROC / "team_matches.csv", parse_dates=["kickoff_time"])
    if league == "epl":
        long = add_epl_timing(long)
    need = set(STATS) | {"big_chances_missed", "xgot", "own_half_passes", "opp_half_passes", "was_fouled", "goals_1h",
                         "goals_2h", "corners_1h", "corners_2h", "goal_minutes"} | set(H2H_STATS)
    for c in need:
        for col in (c, f"opp_{c}"):
            if col not in long:
                long[col] = np.nan
    me = pd.read_csv(OUT / "match_elo.csv")[["match_key", "team", "elo_pre", "opp_elo_pre"]]
    long = long.merge(me, on=["match_key", "team"], how="left")
    rich = long.xg.notna().any()
    fcol, acol, flab = ("xg", "opp_xg", "xG") if rich else ("shots_on_target", "opp_shots_on_target", "shots on target")
    if not rich and long.shots_on_target.isna().all():
        fcol, acol, flab = "goals", "opp_goals", "goals"
    dom_path = PROC / "domestic.json"
    domestic = json.loads(dom_path.read_text()) if dom_path.exists() else {}
    teams = pd.read_csv(PROC / "teams.csv")
    fixtures = pd.read_csv(PROC / "fixtures.csv", parse_dates=["kickoff_time"])
    names = dict(zip(teams.team_key, teams.name))
    short = dict(zip(teams.team_key, teams.short_name.fillna("")))
    cur_teams = teams[teams.in_current_season].team_key.tolist()
    elo = json.loads((OUT / "elo.json").read_text())
    report = json.loads((OUT / "model_report.json").read_text())
    matrix = json.loads((OUT / "matchup_matrix.json").read_text())
    try:
        preds = pd.read_csv(OUT / "predictions.csv")
    except pd.errors.EmptyDataError:  # no fixtures to predict
        preds = pd.DataFrame(columns=["match_key", "gameweek", "kickoff_time", "home_key", "away_key"])
    vb_path = OUT / "value_bets.json"
    value_bets = json.loads(vb_path.read_text()) if vb_path.exists() else None

    # rolling form across seasons, so the 10-match window is full from matchday 1
    long = long.sort_values("kickoff_time")
    for w in (5, 10):
        g = long.groupby("team")
        for c, src in (("pts", "points"), ("f", fcol), ("a", acol), ("gf", "goals"), ("ga", "opp_goals")):
            long[f"r{w}_{c}"] = g[src].transform(lambda x: x.rolling(w, min_periods=1).mean())
    cur = long[long.season == CURRENT_SEASON]
    league_avgs = {s: r(cur[s].mean()) for s in STATS}
    opp_avgs = cur.groupby("team").agg(avg_xg=("xg", "mean"), avg_xga=("opp_xg", "mean"),
                                       avg_gf=("goals", "mean"), avg_ga=("opp_goals", "mean"))

    # opponent tier by current Elo rank (top 6 / middle 8 / bottom 6; 30/40/30% in bigger fields)
    rank = {t: i for i, t in enumerate(sorted(cur_teams, key=lambda t: -elo.get(t, 1400)))}
    n_top = 6 if len(cur_teams) <= 20 else round(len(cur_teams) * 0.3)
    n_mid = 8 if len(cur_teams) <= 20 else len(cur_teams) - 2 * n_top
    tiers = [n_top, n_mid, len(cur_teams) - n_top - n_mid]
    tier = lambda t: "top" if rank.get(t, 999) < n_top else "middle" if rank.get(t, 999) < n_top + n_mid else "bottom"
    recent = long[long.season >= "2025-2026"].copy()
    recent["opp_tier"] = recent.opponent.map(tier)

    profiles, flat, kflat = {}, [], []
    for t in cur_teams:
        d = cur[cur.team == t].sort_values("kickoff_time")
        nxt = fixtures[(fixtures.home_key == t) | (fixtures.away_key == t)].sort_values("kickoff_time").head(5)
        opps = [a if h == t else h for h, a in zip(nxt.home_key, nxt.away_key)]
        next5 = float(np.mean([elo[o] for o in opps])) if opps else None
        k = kpis(d, opp_avgs, league_avgs, next5, domestic.get(t))
        last5, prev = d.tail(5), d.iloc[:-5]
        dcol = ("xg", "opp_xg") if rich else ("goals", "opp_goals")
        xgd_l5 = (last5[dcol[0]] - last5[dcol[1]]).mean()
        xgd_season = (d[dcol[0]] - d[dcol[1]]).mean()
        p = {"key": t, "name": names[t], "short": short[t], "elo": elo.get(t),
             "season": agg(d), "home": agg(d[d.is_home == 1]), "away": agg(d[d.is_home == 0]),
             "last5": agg(last5), "last10": agg(long[long.team == t].tail(10)), "form": "".join(d.result.tail(5)),
             "kpi": k, "timing": timing(d),
             "trend": {"xgd_last5": r(xgd_l5), "xgd_season": r(xgd_season), "delta": r(xgd_l5 - xgd_season),
                       "ppg_last5": r(last5.points.mean()), "ppg_before": r(prev.points.mean()) if len(prev) else None},
             "next5": opps, "domestic": domestic.get(t),
             "vs_tier": {x: agg(recent[(recent.team == t) & (recent.opp_tier == x)]) for x in ("top", "middle", "bottom")},
             "matches": [
                 {"date": x.kickoff_time.strftime("%Y-%m-%d"), "gw": int(x.gameweek), "opp": x.opponent,
                  "home": int(x.is_home), "gf": int(x.goals), "ga": int(x.opp_goals), "res": x.result,
                  "elo": r(x.elo_pre, 0), **{f"r{w}_{c}": r(getattr(x, f"r{w}_{c}"), 2) for w in (5, 10) for c in ("pts", "f", "a")},
                  **{s: r(getattr(x, s), 1) for s in H2H_STATS}, **{f"o_{s}": r(getattr(x, f"opp_{s}"), 1) for s in H2H_STATS}}
                 for x in d.itertuples()]}
        profiles[t] = p
        row = {"team_key": t, "team": names[t], "elo": elo.get(t), **{x: p["season"][x] for x in
               ("played", "w", "d", "l", "points", "gf", "ga")}}
        row.update({f"for_{s}": v for s, v in p["season"]["for"].items()})
        row.update({f"against_{s}": v for s, v in p["season"]["against"].items()})
        flat.append(row)
        kflat.append({"team_key": t, "team": names[t], **k, **{f"rate_{x}": v for x, v in p["season"]["rates"].items()}})
    pd.DataFrame(flat).sort_values(["points", "gf"], ascending=False).to_csv(OUT / "team_profiles.csv", index=False)
    pd.DataFrame(kflat).to_csv(OUT / "team_kpis.csv", index=False)

    meta = {k: v for k, v in KPI_META.items() if any(profiles[t]["kpi"].get(k) is not None for t in cur_teams)}
    stats_avail = [x for x in STATS if cur[x].notna().any()]
    # ranks for every KPI (1 = best)
    for key, (_, _, hib, _, _) in meta.items():
        vals = {t: profiles[t]["kpi"].get(key) for t in cur_teams}
        order = sorted([t for t in cur_teams if vals[t] is not None], key=lambda t: -vals[t] if hib else vals[t])
        for i, t in enumerate(order):
            profiles[t].setdefault("kpi_rank", {})[key] = i + 1

    # head-to-head: every meeting in the dataset (2024/25 onward), per pair
    h2h = {}
    for (a, b), g in long.groupby(["team", "opponent"]):
        if a not in cur_teams or b not in cur_teams or a >= b:
            continue
        g = g.sort_values("kickoff_time")
        h2h[f"{a}|{b}"] = [
            {"date": x.kickoff_time.strftime("%Y-%m-%d"), "season": x.season, "a_home": int(x.is_home),
             **{f"a_{s}": r(getattr(x, s), 1) for s in H2H_STATS}, **{f"b_{s}": r(getattr(x, f"opp_{s}"), 1) for s in H2H_STATS}}
            for x in g.itertuples()]

    data = {
        "generated": pd.Timestamp.now("UTC").strftime("%Y-%m-%d %H:%M UTC"),
        "season": CURRENT_SEASON, "last_match": cur.kickoff_time.max().strftime("%Y-%m-%d"),
        "n_matches_season": int(len(cur) // 2), "n_matches_total": int(len(long) // 2),
        "league_key": league, "league_name": LEAGUE_NAMES[league], "rich": bool(rich),
        "europe": league in EUROPE, "tiers": tiers,
        "sources": SOURCES["epl" if league == "epl" else "europe" if league in EUROPE else "other"],
        "stats": stats_avail, "form_metric": flab, "trend_metric": "xG difference" if rich else "goal difference",
        "teams": profiles, "order": sorted(cur_teams, key=lambda t: names[t]), "league": league_avgs,
        "kpi_meta": {k: {"label": v[0], "group": v[1], "hib": v[2], "dp": v[3], "help": v[4]} for k, v in meta.items()},
        "hit_rates": {k: v for k, v in HIT_RATES.items() if any(profiles[t]["season"]["rates"].get(k) is not None for t in cur_teams)},
        "h2h": h2h, "correlations": correlations(long), "matrix": matrix, "report": report,
        "fixtures": json.loads(preds.to_json(orient="records")),
        "value_bets": value_bets if value_bets and not value_bets.get("sample") else None,
    }
    (OUT / "screener_data.json").write_text(json.dumps(data, separators=(",", ":")))
    print(f"{LEAGUE_NAMES[league]} profiles: {len(profiles)} teams, KPIs: {len(meta)}, h2h pairs: {len(h2h)}, size {len(json.dumps(data))//1024} KB")


if __name__ == "__main__":
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else "epl")
