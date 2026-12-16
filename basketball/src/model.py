"""Basketball prediction models (EuroLeague and NBA), walk-forward back-test and predictions.

Three models each give an expected score for both teams (Elo gives the margin only):
  ratings  opponent-adjusted offensive/defensive efficiency (points per 100 possessions)
           and pace per club, fitted by weighted ridge regression with time decay
  elo      margin-of-victory Elo carried across seasons; margin = Elo gap / scale
  stats    ridge + gradient boosting on pre-game rolling box-score features
           (four factors, ratings, pace, Elo) predicting each team's points
  blend    weighted average of the three, weights fitted on last season's second half
           (walk-forward), shrunk halfway to equal

Win probability, spreads and totals come from a normal distribution around the blended
margin and total, with spreads (standard deviations) measured on back-test errors.
There are no draws: a tie after regulation goes to overtime.

Outputs (output/): model_report.json, predictions.csv, matchup.json, elo.json, backtest.csv
"""
from __future__ import annotations

import json
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from league import L

warnings.filterwarnings("ignore")
ROOT = L.root
PROC = ROOT / "data" / "processed"
OUT = ROOT / "output"
MODELS = ["ratings", "elo", "stats"]

# ---------------------------------------------------------------- features


def four_factors(df: pd.DataFrame, p: str = "") -> pd.DataFrame:
    """Per-game rates for one side (p='' own, p='opp_' opponent)."""
    fga = df[p + "fg2a"] + df[p + "fg3a"]
    fgm = df[p + "fg2m"] + df[p + "fg3m"]
    o = "opp_" if p == "" else ""
    out = pd.DataFrame(index=df.index)
    out["ortg"] = df[p + "pts"] / df["poss"] * 100
    out["efg"] = (fgm + 0.5 * df[p + "fg3m"]) / fga.clip(lower=1)
    out["tov_pct"] = df[p + "tov"] / df["poss"]
    out["orb_pct"] = df[p + "oreb"] / (df[p + "oreb"] + df[o + "dreb"]).clip(lower=1)
    out["ftr"] = df[p + "fta"] / fga.clip(lower=1)
    out["three_rate"] = df[p + "fg3a"] / fga.clip(lower=1)
    return out


ROLL = ["ortg", "efg", "tov_pct", "orb_pct", "ftr", "three_rate"]


def rolling_features(T: pd.DataFrame, half_life: float = 8.0) -> pd.DataFrame:
    """Each team's exponentially weighted averages from games before this one."""
    own, opp = four_factors(T, ""), four_factors(T, "opp_")
    F = pd.concat([own.add_prefix("o_"), opp.add_prefix("d_")], axis=1)
    F["pace"] = T["pace"]
    F["pts"] = T["pts"]
    F["team"] = T["team"].values
    cols = [c for c in F.columns if c != "team"]
    alpha = 1 - 0.5 ** (1 / half_life)
    R = F.groupby("team")[cols].transform(lambda s: s.shift(1).ewm(alpha=alpha, min_periods=1).mean())
    R["n_prev"] = T.groupby("team").cumcount()
    return R

# ---------------------------------------------------------------- Elo


class Elo:
    def __init__(self, k: float = L.elo_k, hfa: float = L.elo_hfa, carry: float = L.elo_carry):
        self.k, self.hfa, self.carry = k, hfa, carry
        self.r: dict[str, float] = {}
        self.season = None

    def pre(self, h: str, a: str) -> tuple[float, float]:
        return self.r.get(h, 1500.0), self.r.get(a, 1500.0)

    def new_season(self, season: str) -> None:
        if self.season is not None and season != self.season:
            self.r = {t: 1500 + self.carry * (v - 1500) for t, v in self.r.items()}
        self.season = season

    def update(self, h: str, a: str, margin: float) -> None:
        rh, ra = self.pre(h, a)
        diff = rh + self.hfa - ra
        exp = 1 / (1 + 10 ** (-diff / 400))
        won = 1.0 if margin > 0 else 0.0
        mov = (abs(margin) + 3) ** 0.8 / (7.5 + 0.006 * (diff if won else -diff))
        delta = self.k * mov * (won - exp)
        self.r[h], self.r[a] = rh + delta, ra - delta


def run_elo(G: pd.DataFrame) -> tuple[pd.DataFrame, Elo, list[dict]]:
    """Pre-game Elo for every game, the final state and a history for charts."""
    e, pre, hist = Elo(), [], []
    for g in G.itertuples():
        e.new_season(g.season)
        rh, ra = e.pre(g.home, g.away)
        pre.append((rh, ra))
        e.update(g.home, g.away, g.home_pts - g.away_pts)
        hist.append({"match_key": g.match_key, "home_elo": round(e.r[g.home], 1), "away_elo": round(e.r[g.away], 1)})
    out = G[["match_key"]].copy()
    out["elo_h"], out["elo_a"] = zip(*pre)
    out["elo_diff"] = out.elo_h - out.elo_a + e.hfa
    return out, e, hist

# ---------------------------------------------------------------- ratings model


class Ratings:
    """pts/100 = mu + off[team] - def[opp] + hfa*side ; poss = p0 + pace[h] + pace[a]."""

    def __init__(self, half_life_days: float = 150.0, alpha: float = 6.0):
        self.hl, self.alpha = half_life_days, alpha

    def fit(self, G: pd.DataFrame, now: pd.Timestamp) -> "Ratings":
        teams = sorted(set(G.home) | set(G.away))
        idx = {t: i for i, t in enumerate(teams)}
        n, m = len(G), len(teams)
        age = (now - pd.to_datetime(G.kickoff_utc, utc=True)).dt.days.clip(lower=0).values
        w = 0.5 ** (age / self.hl)
        X = np.zeros((2 * n, 2 * m + 1))
        y = np.zeros(2 * n)
        for r, g in enumerate(G.itertuples()):
            hi, ai = idx[g.home], idx[g.away]
            X[2 * r, hi], X[2 * r, m + ai], X[2 * r, 2 * m] = 1, -1, 1
            X[2 * r + 1, ai], X[2 * r + 1, m + hi], X[2 * r + 1, 2 * m] = 1, -1, -1
            y[2 * r], y[2 * r + 1] = g.home_pts / g.poss * 100, g.away_pts / g.poss * 100
        ww = np.repeat(w, 2)
        self.eff = Ridge(alpha=self.alpha).fit(X, y, sample_weight=ww)
        P = np.zeros((n, m))
        for r, g in enumerate(G.itertuples()):
            P[r, idx[g.home]] = 1
            P[r, idx[g.away]] = 1
        self.pace = Ridge(alpha=self.alpha).fit(P, G.pace.values, sample_weight=w)
        self.idx, self.m = idx, m
        c = self.eff.coef_
        self.table = {t: {"off": self.eff.intercept_ + c[i], "def": self.eff.intercept_ - c[m + i],
                          "pace": self.pace.intercept_ + 2 * self.pace.coef_[i]} for t, i in idx.items()}
        self.hfa = c[2 * m]
        return self

    def predict(self, h: str, a: str) -> tuple[float, float]:
        m, c, i = self.m, self.eff.coef_, self.idx
        mu = self.eff.intercept_
        hi, ai = i.get(h), i.get(a)
        oh = c[hi] if hi is not None else 0.0
        oa = c[ai] if ai is not None else 0.0
        dh = c[m + hi] if hi is not None else 0.0
        da = c[m + ai] if ai is not None else 0.0
        poss = self.pace.intercept_ + (self.pace.coef_[hi] if hi is not None else 0) + (self.pace.coef_[ai] if ai is not None else 0)
        ph = (mu + oh - da + self.hfa) * poss / 100
        pa = (mu + oa - dh - self.hfa) * poss / 100
        return ph, pa

# ---------------------------------------------------------------- stats model


def stat_rows(T: pd.DataFrame, R: pd.DataFrame, elo: pd.DataFrame) -> pd.DataFrame:
    """One row per team-game: own rolling offence, opponent's rolling defence, home, Elo gap."""
    E = elo.set_index("match_key")
    D = pd.DataFrame(index=T.index)
    D["match_key"], D["team"], D["opp"], D["is_home"] = T.match_key, T.team, T.opp, T.is_home
    D["kickoff_utc"], D["pts"] = T.kickoff_utc, T.pts
    opp_idx = T.reset_index().set_index(["match_key", "team"])["index"]
    oi = opp_idx.reindex(list(zip(T.match_key, T.opp))).values
    for c in ROLL:
        D["own_o_" + c] = R["o_" + c].values
        D["own_d_" + c] = R["d_" + c].values
        D["opp_o_" + c] = R["o_" + c].values[oi]
        D["opp_d_" + c] = R["d_" + c].values[oi]
    D["own_pace"], D["opp_pace"] = R["pace"].values, R["pace"].values[oi]
    D["own_n"], D["opp_n"] = R["n_prev"].values, R["n_prev"].values[oi]
    ed = E.reindex(T.match_key)["elo_diff"].values
    D["elo_gap"] = np.where(T.is_home.values == 1, ed, -ed)
    return D


FEATS = [p + s + c for p in ("own_", "opp_") for s in ("o_", "d_") for c in ROLL] + ["own_pace", "opp_pace", "elo_gap", "is_home"]


class Stats:
    def fit(self, D: pd.DataFrame) -> "Stats":
        D = D[(D.own_n >= 3) & (D.opp_n >= 3)].dropna(subset=FEATS)
        X, y = D[FEATS].values, D.pts.values
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        Z = (X - self.mu) / self.sd
        self.lin = Ridge(alpha=30.0).fit(Z, y)
        self.gbm = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.04, max_iter=180, min_samples_leaf=30,
                                                 l2_regularization=1.0, random_state=0).fit(Z, y)
        return self

    def predict_rows(self, X: np.ndarray) -> np.ndarray:
        Z = (X - self.mu) / self.sd
        return 0.5 * self.lin.predict(Z) + 0.5 * self.gbm.predict(Z)

# ---------------------------------------------------------------- distribution helpers


def markets(mh: float, ma: float, sd_m: float, sd_t: float, ot_scale: float = 1.0) -> dict:
    """All markets from expected points and the spreads of margin and total."""
    mar, tot = mh - ma, mh + ma
    p_home = float(norm.cdf(mar / sd_m))
    # team totals: independent parts of margin/total -> sd of each team's points
    sd_team = math.sqrt((sd_m ** 2 + sd_t ** 2) / 4)
    out = {"exp_home_pts": round(mh, 2), "exp_away_pts": round(ma, 2), "exp_margin": round(mar, 2), "exp_total": round(tot, 2),
           "p_home_win": round(p_home, 4), "p_away_win": round(1 - p_home, 4),
           "p_overtime": round(float(min(0.2, norm.pdf(mar / sd_m) / sd_m * ot_scale)), 4)}
    for line in np.arange(-25.5, 26, 1.0):  # home handicap: home + line beats away
        out[f"p_home_cover_{line:+.1f}"] = round(float(norm.cdf((mar + line) / sd_m)), 4)
    for line in np.arange(*L.total_grid, 1.0):
        out[f"p_total_over_{line:.1f}"] = round(float(1 - norm.cdf((line - tot) / sd_t)), 4)
    for side, mu in (("home", mh), ("away", ma)):
        for line in np.arange(*L.team_grid, 1.0):
            out[f"p_{side}_over_{line:.1f}"] = round(float(1 - norm.cdf((line - mu) / sd_team)), 4)
    bands = [(0.5, 5.5), (5.5, 10.5), (10.5, 15.5), (15.5, 99)]
    for lo, hi in bands:
        tag = f"{int(lo + .5)}_{int(hi - .5) if hi < 99 else 'plus'}"
        out[f"p_home_by_{tag}"] = round(float(norm.cdf((mar - lo) / sd_m) - norm.cdf((mar - hi) / sd_m)), 4)
        out[f"p_away_by_{tag}"] = round(float(norm.cdf((-mar - lo) / sd_m) - norm.cdf((-mar - hi) / sd_m)), 4)
    return out


def fair_line(mu: float, step: float = 0.5) -> float:
    return round(mu / step) * step

# ---------------------------------------------------------------- walk-forward


class Suite:
    """Fits all models on games before `now` and predicts any pairing."""

    def __init__(self, G: pd.DataFrame, D: pd.DataFrame, elo_pre: pd.DataFrame, elo_scale: float):
        self.G, self.D, self.elo_pre, self.elo_scale = G, D, elo_pre, elo_scale

    def fit(self, now: pd.Timestamp) -> "Suite":
        past = self.G[pd.to_datetime(self.G.kickoff_utc, utc=True) < now]
        self.ratings = Ratings().fit(past, now)
        dpast = self.D[pd.to_datetime(self.D.kickoff_utc, utc=True) < now]
        self.stats = Stats().fit(dpast)
        self.avg_total = past.tail(300).eval("home_pts + away_pts").mean()
        return self

    def elo_margin(self, elo_diff: float) -> float:
        return elo_diff / self.elo_scale


def backtest(G, D, elo_pre, elo_scale, start: pd.Timestamp) -> pd.DataFrame:
    """Refit every 7 days, predict the next 7 days' games."""
    k = pd.to_datetime(G.kickoff_utc, utc=True)
    rows = []
    t = start
    end = k.max() + pd.Timedelta(days=1)
    s = Suite(G, D, elo_pre, elo_scale)
    Didx = D.set_index(["match_key", "team"])
    E = elo_pre.set_index("match_key")
    while t < end:
        nxt = t + pd.Timedelta(days=7)
        block = G[(k >= t) & (k < nxt)]
        if len(block):
            s.fit(t)
            for g in block.itertuples():
                rh, ra = s.ratings.predict(g.home, g.away)
                em = s.elo_margin(E.loc[g.match_key, "elo_diff"])
                xh = Didx.loc[(g.match_key, g.home), FEATS].values.astype(float)[None]
                xa = Didx.loc[(g.match_key, g.away), FEATS].values.astype(float)[None]
                if np.isnan(xh).any() or np.isnan(xa).any():
                    sh, sa = rh, ra
                else:
                    sh, sa = s.stats.predict_rows(xh)[0], s.stats.predict_rows(xa)[0]
                rows.append({"season": g.season, "match_key": g.match_key, "kickoff_utc": g.kickoff_utc, "home": g.home, "away": g.away,
                             "home_pts": g.home_pts, "away_pts": g.away_pts, "ot": g.ot,
                             "ratings_margin": rh - ra, "ratings_total": rh + ra, "elo_margin": em, "elo_total": np.nan,
                             "stats_margin": sh - sa, "stats_total": sh + sa, "avg_total": s.avg_total})
        t = nxt
    return pd.DataFrame(rows)


def fit_weights(B: pd.DataFrame, kind: str, models: list[str]) -> dict[str, float]:
    y = (B.home_pts - B.away_pts) if kind == "margin" else (B.home_pts + B.away_pts)
    X = B[[f"{m}_{kind}" for m in models]].values

    def loss(z):
        w = np.exp(z) / np.exp(z).sum()
        return np.mean((X @ w - y) ** 2)
    z = minimize(loss, np.zeros(len(models)), method="Nelder-Mead").x
    w = np.exp(z) / np.exp(z).sum()
    w = 0.5 * w + 0.5 / len(models)  # shrink halfway to equal, like the football blend
    return {m: round(float(v), 3) for m, v in zip(models, w)}


def score(B: pd.DataFrame, margin_col: str, total_col: str | None, sd_m: float, sd_t: float) -> dict:
    y_m = B.home_pts - B.away_pts
    y_t = B.home_pts + B.away_pts
    p = norm.cdf(B[margin_col] / sd_m).clip(0.01, 0.99)
    won = (y_m > 0).astype(float)
    out = {"games": int(len(B)), "margin_mae": round(float(np.mean(np.abs(B[margin_col] - y_m))), 2),
           "win_logloss": round(float(-np.mean(won * np.log(p) + (1 - won) * np.log(1 - p))), 4),
           "win_brier": round(float(np.mean((p - won) ** 2)), 4),
           "win_accuracy": round(float(np.mean((p > 0.5) == (won == 1))), 3)}
    if total_col:
        out["total_mae"] = round(float(np.mean(np.abs(B[total_col] - y_t))), 2)
    return out


def main() -> None:
    OUT.mkdir(exist_ok=True)
    G = pd.read_csv(PROC / "games.csv")
    T = pd.read_csv(PROC / "team_games.csv")
    F = pd.read_csv(PROC / "fixtures.csv")
    teams = pd.read_csv(PROC / "teams.csv")
    G = G.sort_values("kickoff_utc").reset_index(drop=True)
    seasons = sorted(G.season.unique())
    cur = seasons[-1]

    elo_pre, elo, elo_hist = run_elo(G)
    margin = G.home_pts - G.away_pts
    elo_scale = float((elo_pre.elo_diff ** 2).sum() / (elo_pre.elo_diff * margin).sum())  # least squares through 0
    R = rolling_features(T)
    D = stat_rows(T, R, elo_pre)

    # back-test: from the middle of the previous season (weights) through the current season (report)
    prev = G[G.season == seasons[-2]] if len(seasons) > 1 else G[G.season == cur]
    kprev = pd.to_datetime(prev.kickoff_utc, utc=True)
    start = kprev.sort_values().iloc[len(prev) // 2]
    B = backtest(G, D, elo_pre, elo_scale, start)
    B.to_csv(OUT / "backtest.csv", index=False)
    W = B[B.season != cur] if (B.season != cur).sum() >= 100 else B
    w_margin = fit_weights(W, "margin", MODELS)
    w_total = fit_weights(W, "total", ["ratings", "stats"])
    for b in (B,):
        b["blend_margin"] = sum(w * b[f"{m}_margin"] for m, w in w_margin.items())
        b["blend_total"] = sum(w * b[f"{m}_total"] for m, w in w_total.items())
    sd_m = float(np.sqrt(np.mean((B.blend_margin - (B.home_pts - B.away_pts)) ** 2)))
    sd_t = float(np.sqrt(np.mean((B.blend_total - (B.home_pts + B.away_pts)) ** 2)))

    # a normal curve puts too little weight on a tie: scale its density at 0 to the observed overtime rate
    dens = norm.pdf(B.blend_margin / sd_m) / sd_m
    ot_scale = float(np.clip(B.ot.mean() / dens.mean(), 0.5, 3.0))

    # report on the current season's games
    C = B[B.season == cur]
    home_rate = float((G[G.season < cur].home_pts > G[G.season < cur].away_pts).mean()) if len(seasons) > 1 else 0.6
    hmar = float((G[G.season < cur].home_pts - G[G.season < cur].away_pts).mean()) if len(seasons) > 1 else 3.0
    C = C.assign(base_margin=hmar, base_total=C.avg_total)
    rep_models = {}
    for m in MODELS + ["blend"]:
        sdm = float(np.sqrt(np.mean((B[f"{m}_margin"] - (B.home_pts - B.away_pts)) ** 2)))
        rep_models[m] = score(C, f"{m}_margin", f"{m}_total" if m != "elo" else None, sdm, sd_t)
    rep_models["baseline"] = score(C, "base_margin", "base_total", float(np.std(C.home_pts - C.away_pts)), sd_t)
    # calibration of blend win probabilities
    p = norm.cdf(C.blend_margin / sd_m)
    cdf = pd.DataFrame({"p": p, "won": (C.home_pts > C.away_pts).astype(float).values})
    cdf["bin"] = pd.cut(cdf.p, [0, .2, .35, .5, .65, .8, 1])
    cal = [{"bin": f"{int(b.left * 100)}-{int(b.right * 100)}%", "games": int(len(g)), "pred": round(float(g.p.mean()), 3),
            "actual": round(float(g.won.mean()), 3)} for b, g in cdf.groupby("bin", observed=True)]
    # over/under hit rate at the model's own fair total
    ou_hit = float(np.mean(((C.home_pts + C.away_pts) > C.blend_total) == (C.blend_total > C.avg_total)))

    # fit on everything for live predictions
    now = pd.Timestamp.now(tz="UTC")
    s = Suite(G, D, elo_pre, elo_scale).fit(now + pd.Timedelta(days=1))
    cur_teams = teams[teams.current == 1].team_key.tolist()

    # rolling features "as of now" for each team: last value after its latest game
    alpha = 1 - 0.5 ** (1 / 8.0)
    own, opp = four_factors(T, ""), four_factors(T, "opp_")
    FF = pd.concat([own.add_prefix("o_"), opp.add_prefix("d_")], axis=1)
    FF["pace"], FF["team"] = T.pace, T.team
    latest = FF.groupby("team")[[c for c in FF.columns if c != "team"]].apply(lambda d: d.ewm(alpha=alpha).mean().iloc[-1])
    nplayed = T.groupby("team").size()

    def predict_pair(h: str, a: str) -> dict:
        rh, ra = s.ratings.predict(h, a)
        diff = elo.r.get(h, 1500) + elo.hfa - elo.r.get(a, 1500)
        em = s.elo_margin(diff)
        if h in latest.index and a in latest.index and nplayed.get(h, 0) >= 3 and nplayed.get(a, 0) >= 3:
            def row(t, o, home):
                v = {}
                for c in ROLL:
                    v["own_o_" + c], v["own_d_" + c] = latest.loc[t, "o_" + c], latest.loc[t, "d_" + c]
                    v["opp_o_" + c], v["opp_d_" + c] = latest.loc[o, "o_" + c], latest.loc[o, "d_" + c]
                v["own_pace"], v["opp_pace"] = latest.loc[t, "pace"], latest.loc[o, "pace"]
                v["elo_gap"], v["is_home"] = (diff if home else -diff), int(home)
                return [v[f] for f in FEATS]
            sh, sa = s.stats.predict_rows(np.array([row(h, a, True), row(a, h, False)]))
        else:
            sh, sa = rh, ra
        mar = {"ratings": rh - ra, "elo": em, "stats": sh - sa}
        tot = {"ratings": rh + ra, "stats": sh + sa}
        bm = sum(w * mar[m] for m, w in w_margin.items())
        bt = sum(w * tot[m] for m, w in w_total.items())
        out = markets((bt + bm) / 2, (bt - bm) / 2, sd_m, sd_t, ot_scale)
        for m in MODELS:
            out[f"m_{m}_margin"] = round(mar[m], 2)
            out[f"m_{m}_p_home"] = round(float(norm.cdf(mar[m] / sd_m)), 4)
            if m in tot:
                out[f"m_{m}_total"] = round(tot[m], 2)
        out["fair_spread_home"] = -fair_line(bm)
        out["fair_total"] = fair_line(bt)
        return out

    preds = []
    for f in F.itertuples():
        preds.append({"match_key": f.match_key, "kickoff_utc": f.kickoff_utc, "round": f.round, "phase": f.phase, "home": f.home, "away": f.away,
                      **predict_pair(f.home, f.away)})
    P = pd.DataFrame(preds)
    P.to_csv(OUT / "predictions.csv", index=False)

    keep = ("exp_", "p_home_win", "p_overtime", "m_", "fair_")
    matrix = {h: {a: {k: v for k, v in predict_pair(h, a).items() if k.startswith(keep)} for a in cur_teams if a != h} for h in cur_teams}
    (OUT / "matchup.json").write_text(json.dumps(matrix))

    table = {t: {"off": round(v["off"], 2), "def": round(v["def"], 2), "net": round(v["off"] - v["def"], 2), "pace": round(v["pace"], 2)}
             for t, v in s.ratings.table.items() if t in cur_teams}
    report = {
        "trained_through": G.kickoff_utc.max(), "games_trained": int(len(G)), "seasons": seasons,
        "backtest": {"from": str(start.date()), "games": int(len(B)), "current_season_games": int(len(C))},
        "weights_margin": w_margin, "weights_total": w_total,
        "sd_margin": round(sd_m, 2), "ot_scale": round(ot_scale, 3), "sd_total": round(sd_t, 2),
        "elo": {"k": elo.k, "home_advantage": elo.hfa, "season_carry": elo.carry, "points_per_elo": round(1 / elo_scale, 4)},
        "ratings_home_advantage_per100": round(float(s.ratings.hfa) * 2, 2),
        "home_win_rate_prev": round(home_rate, 3), "home_margin_prev": round(hmar, 2),
        "models": rep_models, "calibration": cal, "total_direction_hit": round(ou_hit, 3),
        "ratings": table,
    }
    (OUT / "model_report.json").write_text(json.dumps(report, indent=1))
    (OUT / "elo.json").write_text(json.dumps({"current": {t: round(v, 1) for t, v in elo.r.items()}, "history": elo_hist}))
    print(f"back-test {len(B)} games ({len(C)} this season); weights margin {w_margin} total {w_total}; sd margin {sd_m:.1f} total {sd_t:.1f}")
    for m, r in rep_models.items():
        print(f"  {m:9s} {r}")
    print(f"predictions: {len(P)} fixtures; matchup matrix {len(cur_teams)} teams")


if __name__ == "__main__":
    main()
