"""How match stats move together, for the Correlations tab.

Three matrices per league, from every finished match since 2024/25:
  team      a team's stat against the same team's other stats
  opponent  a team's stat against its opponent's stats in the same match
  total     both teams added up (what "total corners" or "total cards" bets settle on)

Each comes in two versions:
  raw       every match, compared with that season's league average
  adjusted  each stat relative to what the club usually makes, what the opponent usually allows and
            home advantage, so it shows what changes from match to match and not that good teams
            have more of everything

Ranges are 99% intervals from resampling whole matches, because the two rows of a match are not
independent (one team's possession is 100 minus the other's). A link whose range includes zero is
marked as unclear.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

CORR_STATS = ["goals", "xg", "big_chances", "shots", "shots_on_target", "touches_opp_box", "corners", "possession", "passes",
              "pass_accuracy", "offsides", "fouls", "yellow_cards", "tackles_won", "interceptions", "clearances", "saves"]
# possession always adds up to 100, and an accuracy can't be added up
NOT_TOTAL = {"possession", "pass_accuracy"}
# The 2024/25 feed counts only tackles won; later seasons count all tackles, which is what bookmakers settle on.
SKIP_SEASONS = {"tackles_won": {"2024-2025"}}
MIN_ROWS = 200
N_BOOT = 600


def pair_corr(A: np.ndarray, B: np.ndarray, w: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Correlation of every column of A with every column of B, each over the rows where both exist."""
    MA, MB = ~np.isnan(A), ~np.isnan(B)
    a, b = np.where(MA, A, 0.0), np.where(MB, B, 0.0)
    W = np.ones(len(A)) if w is None else w
    wa, wMA = a * W[:, None], MA * W[:, None]
    n = wMA.T @ MB
    with np.errstate(invalid="ignore", divide="ignore"):
        ma, mb = wa.T @ MB / n, wMA.T @ b / n
        va = (wa * a).T @ MB / n - ma ** 2
        vb = wMA.T @ b ** 2 / n - mb ** 2
        r = (wa.T @ b / n - ma * mb) / np.sqrt(va * vb)
    return np.clip(r, -1, 1), n


def adjust(y: pd.Series, d: pd.DataFrame) -> pd.Series:
    """What is left of a stat after the club's season level, the opponent's season level and home advantage."""
    ok = y.notna()
    s = d[ok]
    X = np.column_stack([pd.get_dummies(s.season + s.team).to_numpy(float), pd.get_dummies(s.season + s.opponent).to_numpy(float),
                         s.is_home.to_numpy(float)])
    v = y[ok].to_numpy(float)
    out = pd.Series(np.nan, index=y.index)
    out[ok] = v - X @ np.linalg.lstsq(X, v, rcond=None)[0]
    return out


def matrix(A: pd.DataFrame, B: pd.DataFrame, match: pd.Series, rng: np.random.Generator) -> dict:
    a, b = A.to_numpy(float), B.to_numpy(float)
    r, n = pair_corr(a, b)
    code, uniq = pd.factorize(match)
    boot = np.stack([pair_corr(a, b, rng.multinomial(len(uniq), np.full(len(uniq), 1 / len(uniq)))[code].astype(float))[0]
                     for _ in range(N_BOOT)])
    lo, hi = np.nanpercentile(boot, [0.5, 99.5], axis=0)
    f = lambda m: [[None if np.isnan(x) else round(float(x), 2) for x in row] for row in m]
    return {"r": f(r), "lo": f(lo), "hi": f(hi), "clear": ((lo > 0) | (hi < 0)).astype(int).tolist(), "n": n.astype(int).tolist(),
            "sd": [round(float(x), 3) for x in np.nanstd(a, axis=0)]}


def thirds(A: pd.DataFrame, B: pd.DataFrame) -> dict:
    """Average of every B stat in the matches where an A stat was in its lowest, middle and highest third."""
    cuts, avg = [], []
    for c in A:
        x = A[c]
        q1, q2 = x.quantile([1 / 3, 2 / 3])
        cuts.append([round(float(q1), 2), round(float(q2), 2)])
        groups = [x <= q1, (x > q1) & (x <= q2), x > q2]
        avg.append([[None if B.loc[g, k].notna().sum() < 30 else round(float(B.loc[g, k].mean()), 2) for g in groups] for k in B])
    return {"cuts": cuts, "avg": avg}


def correlations(long: pd.DataFrame) -> dict | None:
    """All matrices for one league, or None when it only has goals (the European cups)."""
    stats = [s for s in CORR_STATS if s in long and long[s].notna().sum() >= MIN_ROWS]
    if len(stats) < 3:
        return None
    d = long.sort_values(["match_key", "is_home"]).reset_index(drop=True)
    d = d[d.groupby("match_key").match_key.transform("size") == 2].reset_index(drop=True)
    raw = d[stats].astype(float)
    for s, seasons in SKIP_SEASONS.items():
        if s in raw:
            raw.loc[d.season.isin(seasons), s] = np.nan
    centred = raw - raw.groupby(d.season).transform("mean")
    adj = pd.DataFrame({s: adjust(raw[s], d) for s in stats})
    # rows come in pairs, so the opponent's row is the neighbour
    swap = np.arange(len(d)) ^ 1
    opp = lambda f: f.iloc[swap].reset_index(drop=True)
    tot = [s for s in stats if s not in NOT_TOTAL]
    both = lambda f: (f[tot] + opp(f)[tot]).iloc[::2].reset_index(drop=True)
    m1 = d.match_key.iloc[::2].reset_index(drop=True)
    rng = np.random.default_rng(7)
    return {
        "stats": stats, "total_stats": tot, "n_matches": int(len(m1)), "seasons": sorted(d.season.unique().tolist()),
        "views": {
            "team": {"raw": matrix(centred, centred, d.match_key, rng), "adjusted": matrix(adj, adj, d.match_key, rng), **thirds(raw, raw)},
            "opponent": {"raw": matrix(centred, opp(centred), d.match_key, rng), "adjusted": matrix(adj, opp(adj), d.match_key, rng), **thirds(raw, opp(raw))},
            "total": {"raw": matrix(both(centred), both(centred), m1, rng), "adjusted": matrix(both(adj), both(adj), m1, rng), **thirds(both(raw), both(raw))},
        },
    }
