"""Fetch and build tables for the Champions League, Europa League and Conference League.

Usage: python3 src/build_europe.py [--no-fetch]

Writes
  data/processed/europe/all_matches.csv   every 2026/27 domestic and European match the strength model reads
  data/processed/<comp>/team_matches.csv  European matches per team (same layout as the domestic leagues)
  data/processed/<comp>/fixtures.csv      remaining European fixtures
  data/processed/<comp>/teams.csv         clubs in the competition
  data/processed/<comp>/domestic.json     each club's domestic league record this season
"""
from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_league import BASIC, CURRENT_SEASON, get, to_long  # noqa: E402
from europe import APP_LEAGUE, COMPS, DISPLAY, DOMESTIC, FOLDER_COUNTRY, OM_BASE, TEAMS  # noqa: E402
from leagues import LEAGUES  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "europe"
PROC = ROOT / "data" / "processed"
CALENDAR_YEAR = {"NOR", "SWE", "FIN", "IRE", "ISL", "KAZ"}


def fetch() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for c in COMPS.values():
        for f in ("results", "fixtures"):
            b = get(f"{OM_BASE}/{c['om']}/{f}_2627.csv")
            if b:
                (RAW / f"{c['om']}_{f}.csv").write_bytes(b)
    for folder in DOMESTIC:
        b = get(f"{OM_BASE}/{folder}/results_2627.csv")
        if b:
            (RAW / f"{folder}_results.csv").write_bytes(b)


# names the feed sometimes uses for a club instead of its usual open-matchday name
ALIASES = {"Bayern Munich": "Bayern München", "Red Star Belgrade": "Crvena Zvezda", "F.C. København": "Copenhagen",
           "FC København": "Copenhagen", "RB Salzburg": "Salzburg", "Red Bull Salzburg": "Salzburg"}
_DROP = {"fc", "afc", "fk", "cf", "sc", "ac", "sk", "if", "aif", "bk", "the"}


def _key(s) -> str:
    words = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower().replace(".", " ").replace("-", " ").split()
    return "".join(w for w in words if w not in _DROP and w.isascii())


def canon_map() -> dict[str, str]:
    """Normalised club name -> TEAMS key, from the key itself, its slug, domestic and display names."""
    out = {}
    for k, v in TEAMS.items():
        for n in (k, v[0], v[3], DISPLAY.get(k)):
            if n:
                out.setdefault(_key(n), k)
    for a, k in ALIASES.items():
        out[_key(a)] = k
    return out


def canon(name):
    """The TEAMS key for a club name as the European feeds write it (unknown names pass through)."""
    if name in TEAMS or not isinstance(name, str):
        return name
    return CANON.get(_key(name), name)


def read(name: str) -> pd.DataFrame:
    p = RAW / name
    df = pd.read_csv(p) if p.exists() and p.stat().st_size > 50 else pd.DataFrame()
    if name.startswith("UEFA_") and len(df):
        for col in ("home", "away"):
            if col in df:
                df[col] = df[col].map(canon)
        # the feed has listed some matches twice, once under each spelling of a club's name
        df = df.drop_duplicates([c for c in ("date", "home", "away") if c in df]).reset_index(drop=True)
    return df


def norm(s) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower() if c.isalnum())


CANON = canon_map()


def all_matches() -> pd.DataFrame:
    """Every domestic + European match, with a global team id and each team's league."""
    dom_to_key = {(v[2], v[3]): v[0] for v in TEAMS.values() if v[2]}
    euro_league = {v[0]: (v[2] or f"solo:{v[0]}") for v in TEAMS.values()}
    rows = []
    for folder in DOMESTIC:
        r = read(f"{folder}_results.csv")
        if r.empty:
            continue
        r = r.dropna(subset=["ft_home", "ft_away"])
        for x in r.itertuples():
            ids = [dom_to_key.get((folder, n), f"{folder}:{n}") for n in (x.home, x.away)]
            rows.append({"date": x.date, "comp": folder, "home": ids[0], "away": ids[1], "hg": int(x.ft_home), "ag": int(x.ft_away),
                         "home_league": folder if ":" in ids[0] else euro_league[ids[0]],
                         "away_league": folder if ":" in ids[1] else euro_league[ids[1]]})
    for ck, c in COMPS.items():
        r = read(f"{c['om']}_results.csv").dropna(subset=["ft_home", "ft_away"])
        for x in r.itertuples():
            h, a = TEAMS[x.home][0], TEAMS[x.away][0]
            rows.append({"date": x.date, "comp": ck, "home": h, "away": a, "hg": int(x.ft_home), "ag": int(x.ft_away),
                         "home_league": euro_league[h], "away_league": euro_league[a]})
    m = pd.DataFrame(rows)
    # a club that plays in a lower division at home (e.g. a cup winner) still belongs to its country
    m["home_country"] = m.home_league.map(lambda l: league_country(l))
    m["away_country"] = m.away_league.map(lambda l: league_country(l))
    return m.sort_values("date").reset_index(drop=True)


def league_country(league: str) -> str:
    if league.startswith("solo:"):
        key = league[5:]
        return next(v[4] for v in TEAMS.values() if v[0] == key)
    return FOLDER_COUNTRY[league]


def domestic_summary(m: pd.DataFrame) -> dict:
    """Each European club's domestic league record, table position and app link."""
    app_keys = {}
    for folder, lg in APP_LEAGUE.items():
        if lg == "epl":
            tf = PROC / "teams.csv"
            if tf.exists():
                t = pd.read_csv(tf)
                amap = {}
                for row in t.itertuples():
                    for a in [row.team_key, row.name, row.short_name, *str(row.aliases).split("|")]:
                        amap[norm(a)] = row.team_key
                amap.update({norm("Man City"): amap.get(norm("Manchester City")), norm("Man Utd"): amap.get(norm("Manchester United"))})
                app_keys[folder] = amap
        else:
            app_keys[folder] = {norm(k): v[0] for k, v in LEAGUES[lg]["teams"].items()}
    out = {}
    for name, (key, _, folder, dname, _) in TEAMS.items():
        if not folder:
            continue
        d = m[m.comp == folder]
        if d.empty:
            continue
        rows = []
        for side, opp in (("home", "away"), ("away", "home")):
            g = d[d[side] == key]
            gf, ga = g["hg" if side == "home" else "ag"], g["ag" if side == "home" else "hg"]
            rows.append(pd.DataFrame({"date": g.date, "gf": gf, "ga": ga}))
        t = pd.concat(rows).sort_values("date")
        if t.empty:
            continue
        res = np.where(t.gf > t.ga, "W", np.where(t.gf == t.ga, "D", "L"))
        pts = int(((t.gf > t.ga) * 3 + (t.gf == t.ga)).sum())
        # table position among all clubs in that league file
        tab = {}
        for x in d.itertuples():
            for tm, f, a in ((x.home, x.hg, x.ag), (x.away, x.ag, x.hg)):
                s = tab.setdefault(tm, [0, 0, 0])
                s[0] += 3 if f > a else 1 if f == a else 0
                s[1] += f - a
                s[2] += 1
        played = [v[2] for v in tab.values()]
        order = sorted(tab, key=lambda k: (-tab[k][0], -tab[k][1]))
        # calendar-year leagues (Nordics, Ireland, Kazakhstan): the 2026/27 file only starts in summer
        partial = folder.split("_")[0] in CALENDAR_YEAR
        full = max(played) - min(played) <= 2 and not partial
        lg = APP_LEAGUE.get(folder)
        out[key] = {
            "league": DOMESTIC[folder], "played": int(len(t)), "w": int((res == "W").sum()), "d": int((res == "D").sum()),
            "l": int((res == "L").sum()), "gf": int(t.gf.sum()), "ga": int(t.ga.sum()), "points": pts,
            "ppg": round(pts / len(t), 2), "form": "".join(res[-5:]),
            "position": order.index(key) + 1 if full else None, "of": len(tab) if full else None,
            "since": str(t.date.min()) if partial else None, "app_league": lg, "app_team": app_keys.get(folder, {}).get(norm(dname)) if lg else None,
        }
    return out


def comp_tables(ck: str, m: pd.DataFrame, dom: dict) -> None:
    c = COMPS[ck]
    out = PROC / ck
    out.mkdir(parents=True, exist_ok=True)
    res, fx = read(f"{c['om']}_results.csv"), read(f"{c['om']}_fixtures.csv")
    missing = (set(res.home) | set(res.away) | set(fx.get("home", [])) | set(fx.get("away", []))) - set(TEAMS)
    if missing:
        raise SystemExit(f"{c['name']}: add these open-matchday team names to src/europe.py: {sorted(missing)}")
    tk = {k: v[0] for k, v in TEAMS.items()}
    w = pd.DataFrame({"date": res.date, "time": res.time.fillna("20:00").astype(str).str[:5],
                      "home_key": res.home.map(tk), "away_key": res.away.map(tk), "home_name": res.home, "away_name": res.away,
                      "home_goals": res.ft_home, "away_goals": res.ft_away, "home_ht": res.ht_home, "away_ht": res.ht_away,
                      "gameweek": res.gw, "goal_minutes": res.goal_minutes})
    for s in BASIC[1:]:
        w[f"home_{s}"] = w[f"away_{s}"] = np.nan
    long = to_long(w)
    long.to_csv(out / "team_matches.csv", index=False)

    fxw = pd.DataFrame({"date": fx.date, "time": fx.time.fillna("20:00").astype(str).str[:5], "gameweek": fx.gw,
                        "home_key": fx.home.map(tk), "away_key": fx.away.map(tk)})
    fxw["kickoff_time"] = pd.to_datetime(fxw.date + " " + fxw.time, utc=True, errors="coerce")
    fxw["match_key"] = fxw.date + "_" + fxw.home_key + "_" + fxw.away_key
    fxw = fxw[~fxw.match_key.isin(long.match_key)]
    fxw = fxw[fxw.kickoff_time >= pd.Timestamp.now("UTC") - pd.Timedelta(hours=3)]

    names = {v[0]: DISPLAY.get(k, k) for k, v in TEAMS.items()}
    keys = sorted(set(long.team) | set(fxw.home_key) | set(fxw.away_key))
    teams = pd.DataFrame([{"team_key": k, "name": names[k], "short_name": next(v[1] for v in TEAMS.values() if v[0] == k),
                           "in_current_season": True,
                           "aliases": "|".join(dict.fromkeys([names[k], *[n for n, v in TEAMS.items() if v[0] == k],
                                                              *[v[3] for v in TEAMS.values() if v[0] == k and v[3]]]))}
                          for k in keys])
    teams.to_csv(out / "teams.csv", index=False)
    fxw["home_name"], fxw["away_name"] = fxw.home_key.map(names), fxw.away_key.map(names)
    fxw["season"] = CURRENT_SEASON
    fxw["home_team_elo"] = fxw["away_team_elo"] = np.nan
    fxw[["match_key", "season", "gameweek", "kickoff_time", "date", "home_key", "away_key", "home_name", "away_name",
         "home_team_elo", "away_team_elo"]].to_csv(out / "fixtures.csv", index=False)
    (out / "domestic.json").write_text(json.dumps({k: dom[k] for k in keys if k in dom}, ensure_ascii=False, indent=1))
    print(f"{c['name']}: {len(long)//2} matches, {len(fxw)} fixtures, {len(keys)} clubs, "
          f"{sum(k in dom for k in keys)} with domestic data")


def main() -> None:
    if "--no-fetch" not in sys.argv:
        fetch()
    m = all_matches()
    (PROC / "europe").mkdir(parents=True, exist_ok=True)
    m.to_csv(PROC / "europe" / "all_matches.csv", index=False)
    print(f"strength model input: {len(m)} matches ({int(m.comp.isin(list(COMPS)).sum())} European) "
          f"across {m.comp.nunique()} competitions")
    dom = domestic_summary(m)
    for ck in COMPS:
        comp_tables(ck, m, dom)


if __name__ == "__main__":
    main()
