"""Chance of each player going over a betting line in his club's next match, if he starts.

Usage: python3 src/model_players.py [--report-only]

All nine competitions are pooled (players keep one id everywhere). For each stat:
  1. Rate: the player's own output per 90 minutes this season, averaged with what is
     usual for his position (PRIOR_90S matches' worth), older matches counting less.
  2. A Poisson regression turns that rate, his usual minutes when starting, what the
     opponent gives up, home advantage and the Elo gap into an expected count.
     Some stats get a curve so standout players aren't pulled back too far.
  3. A negative-binomial spread fitted on past misses turns the count into P(over line).
Everything is computed from matches played before the day of the match, so the
back-test (refitted every week, scored on starters only) has no look-ahead.
PARAMS were chosen on matches before TEST_FROM; the report covers matches since then.

The chance assumes the player starts: the data has no team news, injuries or suspensions.

Reads output/[<league>/]player_matches.csv, match_elo.csv, elo.json and predictions.csv.
Writes output/player_model_report.json and adds "pred", "model" and "last5" to
screener/data/<league>_players.json. Run after build_players.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps
from scipy.optimize import minimize_scalar
from sklearn.linear_model import PoissonRegressor

ROOT = Path(__file__).resolve().parents[1]
OUT, DATA = ROOT / "output", ROOT / "screener" / "data"
LEAGUES = ["epl", "championship", "laliga", "bundesliga", "seriea", "ligue1", "ucl", "uel", "uecl"]
EURO = {"ucl", "uel", "uecl"}

TEST_FROM = pd.Timestamp("2026-11-01")
TRAIN_FROM = pd.Timestamp("2026-09-01")   # before this nobody has a history to learn from
PROPS = {"shots": ["shots"], "sot": ["sot"], "goals": ["goals"], "assists": ["assists"], "ga": ["goals", "assists"],
         "fouls": ["fouls"], "fouled": ["fouled"], "cards": ["yellow", "red"], "tackles": ["tackles"],
         "chances": ["chances"], "saves": ["saves"]}
LINES = {"shots": [.5, 1.5, 2.5], "sot": [.5, 1.5], "goals": [.5], "assists": [.5], "ga": [.5], "fouls": [.5, 1.5, 2.5],
         "fouled": [.5, 1.5, 2.5], "cards": [.5], "tackles": [.5, 1.5, 2.5], "chances": [.5, 1.5, 2.5], "saves": [1.5, 2.5, 3.5]}
# stats that carry extra signal for a rarer one (a striker's shots say more about his next goal than his goals do)
HELPERS = {"goals": ["shots", "sot"], "ga": ["shots", "sot"], "sot": ["shots"], "assists": ["shots", "fouled"], "cards": ["fouls"]}
# stat -> (weight of the position average in 90s, half-life in days of the player's own matches)
PARAMS = {k: (n, 150) for k, n in {"shots": 6, "sot": 8, "goals": 12, "assists": 14, "ga": 12, "fouls": 6, "fouled": 6,
                                   "cards": 20, "tackles": 6, "chances": 6, "saves": 14}.items()}
# same idea for the baseline: matches' worth of the position's hit rate mixed into the player's own
SMOOTH = {"shots": 12, "sot": 20, "goals": 30, "assists": 40, "ga": 20, "fouls": 20, "fouled": 8, "cards": 40,
          "tackles": 12, "chances": 12, "saves": 20}
# Stats where standout players pull further ahead than a straight line in the rate allows: the expected count above
# which the model may bend upwards (about the average starter's). Without it, top scorers' chances came out too low.
# Assists, goals + assists, fouls and saves did worse with it before TEST_FROM, so they go without.
CURVE = {"shots": 1.1, "sot": .35, "goals": .11, "tackles": 1.4, "chances": .9}
OPP_K = 6                                  # matches' worth of an average opponent mixed into every opponent
MIN_K = 3                                  # starts' worth of the position's usual minutes

GROUPS = {"G": "GK", "CD": "CB", "SW": "CB", "LB": "FB", "RB": "FB", "LM": "WM", "RM": "WM", "CM": "CM", "DM": "CM", "M": "CM",
          "AM": "AM", "LF": "AM", "RF": "AM", "F": "FW", "CF": "FW", "RCF": "FW", "LCF": "FW"}


def folder(lg: str) -> Path:
    return OUT if lg == "epl" else OUT / lg


def load() -> pd.DataFrame:
    parts = []
    for lg in LEAGUES:
        f = folder(lg) / "player_matches.csv"
        if not f.exists():
            print(f"::warning::no player matches for {lg}")
            continue
        d = pd.read_csv(f).assign(lg=lg)
        elo = pd.read_csv(folder(lg) / "match_elo.csv", usecols=["match_key", "team", "elo_pre", "opp_elo_pre"])
        parts.append(d.merge(elo, on=["match_key", "team"], how="left"))
    df = pd.concat(parts, ignore_index=True)
    for c in ("tackles", "chances"):
        if c not in df:
            df[c] = np.nan
    df["date"] = pd.to_datetime(df.match_key.str[:10])
    df["elo_gap"] = ((df.elo_pre - df.opp_elo_pre) / 100).fillna(0)
    df["pos"] = df.position.str.split("-").str[0].map(GROUPS)   # None for substitutes
    for k, cols in PROPS.items():
        df[f"y_{k}"] = df[cols].sum(axis=1, min_count=len(cols)).astype(float)
    return df.sort_values(["date", "match_key", "team"], kind="stable").reset_index(drop=True)


def before(df: pd.DataFrame, by: list[str], cols: list[str], half_life: float | None = None) -> pd.DataFrame:
    """Sum of cols over the group's rows on earlier dates, optionally fading with age."""
    day = (df.date - df.date.min()).dt.days
    w = np.exp2(day / half_life) if half_life else pd.Series(1.0, df.index)
    t = df[cols].mul(w, axis=0).assign(date=df.date, **{b: df[b] for b in by})
    g = t.groupby([*by, "date"])[cols].sum().sort_index()
    past = g.groupby(level=by).cumsum() - g
    out = df[[*by, "date"]].merge(past.reset_index(), on=[*by, "date"], how="left")[cols].fillna(0)
    out.index = df.index
    return out.div(w, axis=0)


def context(df: pd.DataFrame) -> pd.DataFrame:
    """What is known about each row's player before that day, whatever the stat."""
    c = pd.DataFrame(index=df.index)
    # usual position: the one he started in most before that day; for a first start, the one in the line-up
    st = df[df.pos.notna()]
    n = st.groupby(["player_id", "date", "pos"]).size().unstack(fill_value=0).groupby(level=0).cumsum()
    usual = n.idxmax(axis=1).rename("usual").reset_index().sort_values("date")
    rows = df[["player_id", "date"]].assign(i=df.index).sort_values("date")
    got = pd.merge_asof(rows, usual, on="date", by="player_id", allow_exact_matches=False).set_index("i").usual
    c["pos"] = got.reindex(df.index).fillna(df.pos).fillna("SUB")
    ok = (df.starter == 1) & df.minutes.notna()
    t = df[["date", "player_id"]].assign(m=df.minutes.where(ok, 0), n=ok.astype(float), pos=c.pos)
    own, grp = before(t, ["player_id"], ["m", "n"], 120), before(t, ["pos"], ["m", "n"])
    usual_min = (grp.m + 80 * 5) / (grp.n + 5)
    c["exp_min"] = (own.m + MIN_K * usual_min) / (own.n + MIN_K)
    c["starts"] = before(t, ["player_id"], ["n"]).n
    return c


def rate(df: pd.DataFrame, c: pd.DataFrame, k: str, prior_90s: float, half_life: float | None) -> pd.Series:
    """Player's expected output per 90, before the match."""
    y, ok = df[f"y_{k}"], df[f"y_{k}"].notna() & df.minutes.notna()
    t = df[["date", "player_id", "lg"]].assign(y=y.where(ok, 0), n=(df.minutes / 90).where(ok, 0), pos=c.pos, all=1)
    grp, tot, lg = before(t, ["pos"], ["y", "n"]), before(t, ["all"], ["y", "n"]), before(t, ["lg"], ["y", "n"])
    base = (tot.y + .5) / (tot.n + 1)
    prior = (grp.y + 20 * base) / (grp.n + 20) * ((lg.y / base + 200) / (lg.n + 200))
    own = before(t, ["player_id"], ["y", "n"], half_life)
    return ((own.y + prior_90s * prior) / (own.n + prior_90s)).clip(lower=1e-3)


def opponent(df: pd.DataFrame, k: str) -> pd.Series:
    """What the opponent has given up in this stat per match, against its competition's average (1 = average)."""
    m = df[df[f"y_{k}"].notna()].groupby(["match_key", "date", "lg", "opponent"])[f"y_{k}"].sum().rename("y").reset_index()
    m["n"] = 1.0
    lg = before(m, ["lg"], ["y", "n"])
    m["r"] = np.where(lg.y > 0, m.y / (lg.y / lg.n.clip(lower=1)).replace(0, np.nan), np.nan)
    m["n"] = m.r.notna().astype(float)
    m["r"] = m.r.fillna(0)
    # rows of df whose match has no such stat still get the opponent's earlier record
    keys = df[["match_key", "date", "opponent"]].drop_duplicates(["match_key", "opponent"])
    m = keys.merge(m[["match_key", "opponent", "r", "n"]], on=["match_key", "opponent"], how="left").fillna({"r": 0, "n": 0})
    p = before(m, ["opponent"], ["r", "n"])
    m["f"] = (p.r + OPP_K) / (p.n + OPP_K)
    return df[["match_key", "opponent"]].merge(m[["match_key", "opponent", "f"]], on=["match_key", "opponent"], how="left").f.set_axis(df.index)


def features(df: pd.DataFrame, c: pd.DataFrame, k: str) -> pd.DataFrame:
    X = pd.DataFrame({"rate": np.log(rate(df, c, k, *PARAMS[k]) * c.exp_min / 90), "opp": np.log(opponent(df, k)),
                      "home": df.is_home.astype(float), "elo": df.elo_gap * ~df.lg.isin(EURO), "elo_eu": df.elo_gap * df.lg.isin(EURO)})
    if k in CURVE:
        X["curve"] = (X.rate - np.log(CURVE[k])).clip(lower=0) ** 2
    for h in HELPERS.get(k, []):
        X[f"h_{h}"] = np.log(rate(df, c, h, *PARAMS[h]))
    return X


def fit(X: pd.DataFrame, y: pd.Series):
    m = PoissonRegressor(alpha=1e-3, max_iter=500).fit(X, y)
    mu = m.predict(X)

    def nll(a):
        return -sps.nbinom.logpmf(y, 1 / a, 1 / (1 + a * mu)).sum()
    return m, float(minimize_scalar(nll, bounds=(1e-4, 2), method="bounded").x)


def over(mu, a: float, line: float):
    return sps.nbinom.sf(np.floor(line), 1 / a, 1 / (1 + a * np.asarray(mu)))


def eligible(df: pd.DataFrame, k: str) -> pd.Series:
    keeper = df.pos == "GK"
    return (df.starter == 1) & df[f"y_{k}"].notna() & (keeper if k == "saves" else ~keeper)


def walk(df: pd.DataFrame, X: pd.DataFrame, k: str, start: pd.Timestamp, end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Expected count and spread for every starter from start on, refitted each week on what came before."""
    ok = eligible(df, k) & (df.date >= TRAIN_FROM)
    test = ok & (df.date >= start) & (df.date < (end or pd.Timestamp.max))
    week = df.date.dt.to_period("W").dt.start_time.clip(lower=start)
    parts = []
    for w, rows in df[test].groupby(week[test]):
        tr = ok & (df.date < w)
        m, a = fit(X[tr], df.loc[tr, f"y_{k}"])
        parts.append(pd.DataFrame({"mu": m.predict(X.loc[rows.index]), "a": a}, index=rows.index))
    return pd.concat(parts)


# --------------------------------------------------------------------------- back-test
def log_loss(p, hit):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return -np.where(hit, np.log(p), np.log(1 - p))


def hit_rate(df: pd.DataFrame, c: pd.DataFrame, k: str, line: float) -> pd.DataFrame:
    """Baselines: his plain hit rate in earlier starts, and the same averaged with his position's."""
    ok = eligible(df, k)
    t = df[["date", "player_id"]].assign(pos=c.pos, h=((df[f"y_{k}"] > line) & ok).astype(float), n=ok.astype(float))
    own, grp = before(t, ["player_id"], ["h", "n"]), before(t, ["pos"], ["h", "n"])
    pos = (grp.h + 1) / (grp.n + 3)
    return pd.DataFrame({"raw": own.h / own.n.replace(0, np.nan), "smooth": (own.h + SMOOTH[k] * pos) / (own.n + SMOOTH[k]), "n": own.n})


def backtest(df: pd.DataFrame, c: pd.DataFrame) -> dict:
    rng = np.random.default_rng(0)
    rep = {}
    for k in PROPS:
        w = walk(df, features(df, c, k), k, TEST_FROM)
        y = df.loc[w.index, f"y_{k}"]
        lines, gains, all_p, all_hit = {}, [], [], []
        for ln in LINES[k]:
            hit, p, b = (y > ln).to_numpy(), over(w.mu, w.a, ln), hit_rate(df, c, k, ln).loc[w.index]
            seen = (b.n >= 5).to_numpy()                     # a plain hit rate needs some history
            lines[str(ln)] = {"n": len(y), "happened": hit.mean(), "predicted": p.mean(), "log_loss": log_loss(p, hit).mean(),
                              "hit_rate_log_loss": log_loss(b.smooth, hit).mean(),
                              "n_history": int(seen.sum()), "brier": ((p - hit) ** 2)[seen].mean(),
                              "plain_hit_rate_brier": ((b.raw - hit) ** 2)[seen].mean()}
            gains.append(log_loss(b.smooth, hit) - log_loss(p, hit))
            all_p.append(p)
            all_hit.append(hit)
        # resample whole matches: team-mates' and opponents' stats move together
        g = pd.DataFrame({"g": np.mean(gains, axis=0), "m": df.loc[w.index, "match_key"]}).groupby("m").g.agg(["sum", "size"]).to_numpy()
        draw = g[rng.integers(0, len(g), (2000, len(g)))].sum(axis=1)
        lo, hi = np.percentile(draw[:, 0] / draw[:, 1], [2.5, 97.5])
        p, hit = np.concatenate(all_p), np.concatenate(all_hit)
        band = pd.cut(p, [0, .1, .2, .3, .4, .5, .6, .7, .8, 1])
        cal = pd.DataFrame({"p": p, "h": hit}).groupby(band, observed=True).agg(n=("p", "size"), predicted=("p", "mean"), happened=("h", "mean"))
        base = np.mean([v["hit_rate_log_loss"] for v in lines.values()])
        gain = g[:, 0].sum() / g[:, 1].sum()
        rep[k] = {"starts": len(y), "matches": len(g), "gain_pct": 100 * gain / base, "gain_low_pct": 100 * lo / base, "gain_high_pct": 100 * hi / base,
                  "beats_hit_rate": bool(lo > 0), "lines": lines,
                  "calibration": [{"band": f"{max(i.left, 0):.0%}-{i.right:.0%}", **r} for i, r in zip(cal.index, cal.to_dict("records"))]}
    return rep


# --------------------------------------------------------------------------- next match
def next_matches(df: pd.DataFrame, today: pd.Timestamp) -> pd.DataFrame:
    """One row per player for his club's next match in each competition."""
    rows = []
    for lg in df.lg.unique():
        f = folder(lg) / "predictions.csv"
        try:
            fx = pd.read_csv(f)
        except (FileNotFoundError, pd.errors.EmptyDataError):
            continue
        if fx.empty:
            continue
        elo = json.loads((folder(lg) / "elo.json").read_text())
        fx = fx[pd.to_datetime(fx.match_key.str[:10]) >= today].sort_values("match_key")
        latest = df[df.lg == lg].drop_duplicates("player_id", keep="last")
        done = set()
        for m in fx.itertuples():
            for t, o, h in ((m.home_key, m.away_key, 1), (m.away_key, m.home_key, 0)):
                if t in done:
                    continue
                done.add(t)
                for pid in latest[latest.team == t].player_id:
                    rows.append({"match_key": m.match_key, "team": t, "opponent": o, "is_home": h, "player_id": pid, "lg": lg, "starter": 1,
                                 "elo_gap": (elo.get(t, 1500) - elo.get(o, 1500)) / 100, "date": pd.Timestamp(m.match_key[:10])})
    return pd.DataFrame(rows)


def recent_starts(df: pd.DataFrame) -> dict:
    """(club, player) -> starts in the club's last five matches, all competitions together. A hint of who is likely to start."""
    m = df.drop_duplicates(["match_key", "team"]).groupby("team").tail(5)[["match_key", "team"]]
    d = df.merge(m, on=["match_key", "team"])
    return {**d.groupby(["team", "player_id"]).starter.sum().to_dict(), **{(t, None): n for t, n in m.groupby("team").size().items()}}


def predict(df: pd.DataFrame, today: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    nxt = next_matches(df, today)
    if nxt.empty:
        return nxt, {}
    full = pd.concat([df, nxt], ignore_index=True)
    new = full.index >= len(df)
    c = context(full)
    full.loc[new, "pos"] = c.pos[new]
    spread = {}
    for k in PROPS:
        X, ok = features(full, c, k), eligible(full, k) & (full.date >= TRAIN_FROM) & ~new
        m, spread[k] = fit(X[ok], full.loc[ok, f"y_{k}"])
        full.loc[new, f"mu_{k}"] = m.predict(X[new])
    full["exp_min"], full["starts"] = c.exp_min, c.starts
    out = full[new & (c.pos != "SUB")]       # players who never started have no usual position or minutes to go on
    last5 = recent_starts(df)
    return out.assign(last5=[int(last5.get((r.team, r.player_id), 0)) for r in out.itertuples()],
                      of=[int(last5.get((r.team, None), 0)) for r in out.itertuples()]), spread


def write(df: pd.DataFrame, nxt: pd.DataFrame, spread: dict, report: dict) -> None:
    clean = json.loads(json.dumps(report), parse_float=lambda x: round(float(x), 4))
    for lg in df.lg.unique():
        f = DATA / f"{lg}_players.json"
        if not f.exists():
            continue
        data = json.loads(f.read_text())
        rows = nxt[nxt.lg == lg] if len(nxt) else nxt
        stats = [k for k in PROPS if df.loc[df.lg == lg, f"y_{k}"].notna().any()]
        data["model"] = {"test_from": str(TEST_FROM.date()), "test_to": str(df.date.max().date()), "stats": stats,
                         "spread": {k: round(spread[k], 4) for k in stats} if spread else {}, "report": {k: clean[k] for k in stats}}
        data["next"] = {t: k for t, k in zip(rows.team, rows.match_key)} if len(rows) else {}
        for p in data["players"].values():
            p.pop("pred", None)
        for r in rows.to_dict("records") if len(rows) else []:
            p = data["players"].get(str(r["player_id"]))
            if p and p["team"] == r["team"]:
                # [starts in the club's last matches, of how many, expected minutes, expected count per stat (null: not for this position)]
                p["pred"] = [r["last5"], r["of"], round(r["exp_min"]),
                             *[round(r[f"mu_{k}"], 3) if (r["pos"] == "GK") == (k == "saves") else None for k in stats]]
        f.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
        print(f"{lg}: next-match chances for {sum('pred' in p for p in data['players'].values())} of {len(data['players'])} players")


def main() -> None:
    df = load()
    report = backtest(df, context(df))
    (OUT / "player_model_report.json").write_text(json.dumps(report, indent=1))
    for k, r in report.items():
        print(f"{k:8s} {r['starts']:6d} starts  log-loss {r['gain_pct']:+.1f}% better than hit rate ({r['gain_low_pct']:+.1f} to {r['gain_high_pct']:+.1f})")
    if "--report-only" not in sys.argv:
        nxt, spread = predict(df, pd.Timestamp.now("UTC").tz_localize(None).normalize())
        write(df, nxt, spread, report)


if __name__ == "__main__":
    main()
