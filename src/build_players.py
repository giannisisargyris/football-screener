"""Per-match player stats for every league and European competition.

Usage: python3 src/build_players.py [epl championship ... uecl] [--no-fetch]

Source: open-matchday players_2627.csv (one row per player who appeared per match):
minutes (repaired, see fix_minutes), starts, goals, assists, shots, shots on target, fouls committed and
suffered, cards and keeper saves. For the Premier League, xG, xA, tackles and
chances created are added from FPL Core Insights' player match stats, which spells
players' names differently, so the two are paired by club, minutes and name.

Writes output/[<league>/]player_matches.csv and screener/data/<league>_players.json.
Run after build_dataset.py, build_league.py and build_europe.py (needs their team_matches.csv).
"""
from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_league import get  # noqa: E402
from europe import ALIASES, COMPS, TEAMS as EURO_TEAMS  # noqa: E402
from leagues import EPL_OM, LEAGUES, OM_BASE  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW, PROC, OUT = ROOT / "data" / "raw", ROOT / "data" / "processed", ROOT / "output"
DATA = ROOT / "screener" / "data"
CURRENT_SEASON = "2026-2027"
ALL = ["epl", *LEAGUES, *COMPS]

BASE = ["goals", "assists", "shots", "sot", "fouls", "fouled", "yellow", "red", "saves"]
EXTRA = ["xg", "xa", "tackles", "chances"]  # Premier League only
RENAME = {"fouls_committed": "fouls", "fouls_suffered": "fouled"}
# FPL Core Insights: 'tackles_won' holds all tackles, won or lost, since 2025/26 ('tackles' is empty)
FPL_COLS = {"xg": "xg", "xa": "xa", "tackles_won": "tackles", "chances_created": "chances"}


def norm(s) -> str:
    s = str(s).translate(str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ı": "i", "ß": "ss", "æ": "ae", "Æ": "Ae"}))
    s = unicodedata.normalize("NFKD", s.replace("&", "and")).encode("ascii", "ignore").decode().lower()
    return "".join(c if c.isalnum() else " " for c in s)


def folder(lg: str) -> str:
    return EPL_OM if lg == "epl" else COMPS[lg]["om"] if lg in COMPS else LEAGUES[lg]["om"]


def team_map(lg: str) -> dict:
    """open-matchday club name (normalised) -> team_key."""
    squash = lambda s: norm(s).replace(" ", "")
    if lg in COMPS:
        m = {squash(k): v[0] for k, v in EURO_TEAMS.items()}
        m.update({squash(a): m[squash(b)] for a, b in ALIASES.items() if squash(b) in m})
        return m
    if lg != "epl":
        return {squash(k): v[0] for k, v in LEAGUES[lg]["teams"].items()}
    m = {}
    for t in pd.read_csv(PROC / "teams.csv").itertuples():
        m.update({squash(a): t.team_key for a in [t.team_key, t.name, *str(t.aliases).split("|")]})
    return m


def position(p: pd.Series) -> str | None:
    """Most common starting position, grouped. None for players who only came off the bench."""
    p = p[p.notna() & (p != "SUB")].str.split("-").str[0]
    if p.empty:
        return None
    x = p.mode().iloc[0]
    if x == "G":
        return "GK"
    if x in ("CD", "LB", "RB", "SW"):
        return "DEF"
    return "FWD" if x in ("F", "CF", "LF", "RF", "RCF", "LCF") else "MID"


def fix_minutes(df: pd.DataFrame) -> pd.Series:
    """Repair minutes for starters who scored, assisted or were booked and later went off.

    For them the feed gives the minute of that first event instead of the minute they left
    (checked against FPL Core Insights: 95% of such rows were wrong, against under 1% of the
    others), and it gives sent-off players 90. Substitutes' minutes are right, so the minutes at
    which a team's substitutes came on, less those of the starters whose exit is known, are the
    exits of the affected starters. With several candidates the order is a best guess (events
    can't come after leaving). Minutes that can't be worked out are left empty."""
    fixed = df.minutes.astype(float).copy()
    event = df[["goals", "assists", "yellow", "red", "own_goals"]].fillna(0).sum(axis=1) > 0
    for _, g in df.groupby(["match_key", "team"]):
        st = g[g.starter == 1]
        sent_off = st[st.red > 0]
        fixed[sent_off.index] = np.nan
        off = st[(st.minutes < 90) & (st.red == 0)]
        bad = off[event[off.index]].sort_values("minutes")
        if bad.empty:
            continue
        entries = sorted(90 - g[g.starter == 0].minutes)
        for m in off[~event[off.index]].minutes:
            near = min(entries, key=lambda e: abs(e - m), default=None)
            if near is not None and abs(near - m) <= 2:
                entries.remove(near)
        ok = len(entries) == len(bad) and all(e >= m - 1 for e, m in zip(entries, bad.minutes))
        fixed[bad.index] = entries if ok else np.nan
    return fixed


def load(lg: str) -> pd.DataFrame:
    raw = pd.read_csv(RAW / "players" / f"{lg}.csv").rename(columns=RENAME)
    tm = team_map(lg)
    key = lambda n: tm.get(norm(n).replace(" ", ""))
    raw["home_key"], raw["away_key"] = raw.home.map(key), raw.away.map(key)
    bad = raw[raw.home_key.isna() | raw.away_key.isna()]
    if len(bad):
        print(f"{lg} players: unmatched club names {sorted({n for n in set(bad.home) | set(bad.away) if key(n) is None})}")
    raw = raw.dropna(subset=["home_key", "away_key"])
    raw["match_key"] = raw.date + "_" + raw.home_key + "_" + raw.away_key
    raw["is_home"] = (raw.side == "H").astype(int)
    raw["team"] = np.where(raw.is_home == 1, raw.home_key, raw.away_key)
    raw["opponent"] = np.where(raw.is_home == 1, raw.away_key, raw.home_key)
    raw[BASE] = raw[BASE].fillna(0).astype(int)
    # two feeds can list the same match twice under different spellings
    raw = raw.drop_duplicates(["match_key", "team", "player_id"]).reset_index(drop=True)
    raw["minutes"] = fix_minutes(raw)
    tms = pd.read_csv((PROC if lg == "epl" else PROC / lg) / "team_matches.csv", usecols=["match_key", "match_id", "season", "gameweek", "kickoff_time", "team", "goals", "opp_goals"])
    tms = tms[tms.season == CURRENT_SEASON].rename(columns={"goals": "team_goals"}).drop(columns="season")
    df = raw.drop(columns=["gw"]).merge(tms, on=["match_key", "team"], how="inner")
    lost = raw.match_key.nunique() - df.match_key.nunique()
    if lost:
        print(f"{lg} players: {lost} matches have no match in team_matches.csv and are left out")
    return df


def add_fpl(df: pd.DataFrame) -> pd.DataFrame:
    """Add xG, xA, tackles and chances created to Premier League rows."""
    d = RAW / CURRENT_SEASON
    files = [f for f in sorted(d.glob("playermatchstats_GW*.csv")) if f.stat().st_size > 50]
    if not files:
        return df
    f = pd.concat([pd.read_csv(x) for x in files], ignore_index=True)
    f = f[f.minutes_played > 0].drop_duplicates(["player_id", "match_id"]).rename(columns={"player_id": "fpl_id"})
    info = pd.read_csv(d / "players.csv").rename(columns={"player_id": "fpl_id"})
    info["fpl_name"] = info.first_name.fillna("") + " " + info.second_name.fillna("") + " " + info.web_name.fillna("")
    f = f.merge(info[["fpl_id", "fpl_name"]], on="fpl_id", how="left")
    # every pairing of the two sources within a match, scored on names and on how often minutes agree
    c = df[["match_id", "player_id", "name", "minutes"]].merge(f[["match_id", "fpl_id", "fpl_name", "minutes_played"]], on="match_id")
    c["close"] = c.minutes.isna() | ((c.minutes - c.minutes_played).abs() <= 4)
    p = c.groupby(["player_id", "fpl_id"]).agg(name=("name", "first"), fpl_name=("fpl_name", "first"), n=("close", "size"), close=("close", "mean")).reset_index()

    def overlap(a, b):
        A, B = set(norm(a).split()), set(norm(b).split())
        return len(A & B) / max(1, len(A))
    p["ov"] = [overlap(a, b) for a, b in zip(p.name, p.fpl_name)]
    apps = df.groupby("player_id").size()
    p["share"] = p.n / p.player_id.map(apps)
    p = p[(p.ov > 0) & (p.close >= .5)]
    p["score"] = p.ov * 2 + p.close + p.share
    pair, used = {}, set()
    for x in p.sort_values("score", ascending=False).itertuples():
        if x.player_id not in pair and x.fpl_id not in used:
            pair[x.player_id] = x.fpl_id
            used.add(x.fpl_id)
    df["fpl_id"] = df.player_id.map(pair)
    add = f[["match_id", "fpl_id", "total_shots", "minutes_played", *FPL_COLS]].rename(columns=FPL_COLS)
    out = df.merge(add, on=["match_id", "fpl_id"], how="left")
    ok = out.tackles.notna()
    # inside a matched row an empty cell means none (the feed leaves zeros blank)
    out.loc[ok, EXTRA] = out.loc[ok, EXTRA].fillna(0)
    out["minutes"] = out.minutes_played.where(ok, out.minutes)
    agree = (out[ok].shots == out[ok].total_shots.fillna(0)).mean()
    print(f"epl players: xG and tackles matched for {ok.mean():.1%} of appearances, shot counts agree on {agree:.1%} of them")
    return out.drop(columns=["total_shots", "minutes_played", "fpl_id"])


def build(lg: str) -> None:
    df = load(lg)
    if lg == "epl":
        df = add_fpl(df)
    df = df.sort_values(["kickoff_time", "match_key", "is_home", "starter"], ascending=[True, True, False, False])
    stats = BASE + [c for c in EXTRA if c in df]
    out = OUT if lg == "epl" else OUT / lg
    out.mkdir(parents=True, exist_ok=True)
    df[["match_key", "gameweek", "team", "opponent", "is_home", "player_id", "name", "position", "starter", "minutes", *stats]].to_csv(
        out / "player_matches.csv", index=False)

    matches, idx = [], {}
    for m in df.drop_duplicates("match_key").itertuples():
        idx[m.match_key] = len(matches)
        hg, ag = (m.team_goals, m.opp_goals) if m.is_home else (m.opp_goals, m.team_goals)
        matches.append([m.date, int(m.gameweek), m.home_key, m.away_key, int(hg), int(ag)])
    num = lambda v, s: None if pd.isna(v) else round(float(v), 2) if s in ("xg", "xa") else int(v)
    players = {}
    for pid, d in df.groupby("player_id", sort=False):
        players[str(pid)] = {
            "name": d.name.iloc[-1], "team": d.team.iloc[-1], "pos": position(d.position),
            # [match index, home, started, minutes, *stats]
            "log": [[idx[r["match_key"]], int(r["is_home"]), int(r["starter"]), num(r["minutes"], "minutes"), *[num(r[s], s) for s in stats]]
                    for r in d.to_dict("records")]}
    data = {"stats": stats, "last_match": df.date.max(), "matches": matches, "players": players}
    DATA.mkdir(parents=True, exist_ok=True)
    f = DATA / f"{lg}_players.json"
    f.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    print(f"{lg} players: {len(players)} players, minutes known for {df.minutes.notna().mean():.1%}, {len(matches)} matches up to {df.date.max()}, {f.stat().st_size // 1024} KB")


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")] or ALL
    (RAW / "players").mkdir(parents=True, exist_ok=True)
    for lg in args:
        # player stats are an extra: a problem in one league must not stop the app from updating
        try:
            if "--no-fetch" not in sys.argv:
                b = get(f"{OM_BASE}/{folder(lg)}/players_2627.csv")
                if b is None:
                    raise RuntimeError("no player file in the feed")
                (RAW / "players" / f"{lg}.csv").write_bytes(b)
            build(lg)
        except Exception as e:
            (DATA / f"{lg}_players.json").unlink(missing_ok=True)
            print(f"::warning::{lg} player stats not updated: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
