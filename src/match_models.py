"""Match outcome models: several ways to get a full score distribution for a fixture,
a back-test of each one on matches it had not seen, and a weighted blend.

Every model gives expected goals for both sides; a Dixon-Coles correction then turns
them into a score matrix (P(home scores i, away scores j)), and every goal market
(1X2, double chance, draw no bet, handicaps, totals, both teams score, clean sheets,
correct score) is read off that matrix, so the markets always agree with each other.

Models
  stats        the existing feature model (GLM + boosting on 12 rolling team stats and Elo)
  dixon_coles  Dixon & Coles (1997): attack and defence strength per team, home advantage,
               fitted on goals by weighted Poisson likelihood with time decay (recent
               matches count more), plus the low-score correction rho
  xg           same strength model fitted on xG instead of goals (Premier League). Leagues
               without xG use shots on target times the league's goals-per-shot-on-target,
               so it's called the "shots" model there
  elo          expected goals from the pre-match Elo gap (Poisson regression on Elo difference)
  blend        weighted average of the score matrices, weights fitted on a hold-out

Back-test: walk forward one week at a time. Each model is refitted on everything
before the week, then predicts the week. Weights are fitted on the second half of
2025/26, and every model is scored on the current season.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import optimize
from scipy import stats as sps
from sklearn.linear_model import PoissonRegressor

MAXG = 10           # score matrix covers 0..MAXG goals per side
HALF_LIFE = 240     # days: a match this old counts half as much in the strength models
RIDGE = 2e-3        # shrinks team strengths toward average (helps promoted clubs)
NEW_ATT, NEW_DEF = -0.2, 0.2  # log-strength for a club with no matches yet (promoted)
MODEL_LABELS = {"stats": "Stats model", "dixon_coles": "Dixon-Coles", "xg": "xG model",
                "shots": "Shots model", "elo": "Elo", "blend": "Blend"}


# --------------------------------------------------------------------------- score matrix
def dc_matrix(lh: float, la: float, rho: float = 0.0) -> np.ndarray:
    k = np.arange(MAXG + 1)
    M = np.outer(sps.poisson.pmf(k, lh), sps.poisson.pmf(k, la))
    M[0, 0] *= max(1 - lh * la * rho, 1e-6)
    M[0, 1] *= max(1 + lh * rho, 1e-6)
    M[1, 0] *= max(1 + la * rho, 1e-6)
    M[1, 1] *= max(1 - rho, 1e-6)
    return M / M.sum()


def dc_loglik_rho(rho: float, hg, ag, lh, la, w) -> float:
    t = np.ones(len(hg))
    m00, m01, m10, m11 = (hg == 0) & (ag == 0), (hg == 0) & (ag == 1), (hg == 1) & (ag == 0), (hg == 1) & (ag == 1)
    t[m00] = 1 - lh[m00] * la[m00] * rho
    t[m01] = 1 + lh[m01] * rho
    t[m10] = 1 + la[m10] * rho
    t[m11] = 1 - rho
    return float(np.sum(w * np.log(np.clip(t, 1e-6, None))))


def fit_rho(hg, ag, lh, la, w=None) -> float:
    w = np.ones(len(hg)) if w is None else w
    r = optimize.minimize_scalar(lambda x: -dc_loglik_rho(x, hg, ag, lh, la, w), bounds=(-0.25, 0.25), method="bounded")
    return float(r.x)


def markets_from_matrix(M: np.ndarray) -> dict:
    """Every goal market from a score matrix (rows = home goals, cols = away goals)."""
    n = M.shape[0]
    i, j = np.indices(M.shape)
    d, tot = i - j, i + j
    ph, pd_, pa = M[d > 0].sum(), M[d == 0].sum(), M[d < 0].sum()
    hm, am = M.sum(1), M.sum(0)
    o = {"p_home_win": ph, "p_draw": pd_, "p_away_win": pa,
         "p_home_or_draw": ph + pd_, "p_away_or_draw": pa + pd_, "p_home_or_away": ph + pa,
         "p_dnb_home": ph / (ph + pa), "p_dnb_away": pa / (ph + pa),
         "p_btts": M[1:, 1:].sum(),
         "p_home_clean_sheet": am[0], "p_away_clean_sheet": hm[0],
         "p_home_win_to_nil": M[1:, 0].sum(), "p_away_win_to_nil": M[0, 1:].sum(),
         "p_btts_and_over_2.5": M[(i > 0) & (j > 0) & (tot > 2)].sum(),
         "xg_home": float((hm * np.arange(n)).sum()), "xg_away": float((am * np.arange(n)).sum())}
    for ln in (0.5, 1.5, 2.5, 3.5, 4.5, 5.5):
        o[f"p_total_goals_over_{ln}"] = M[tot > ln].sum()
    for ln in (0.5, 1.5, 2.5, 3.5):
        o[f"p_home_goals_over_{ln}"] = hm[np.arange(n) > ln].sum()
        o[f"p_away_goals_over_{ln}"] = am[np.arange(n) > ln].sum()
    for h in (1.5, 2.5):  # Asian handicap half lines: home -1.5 means home wins by 2+
        o[f"p_home_minus_{h}"] = M[d > h].sum()
        o[f"p_away_minus_{h}"] = M[-d > h].sum()
    for k in range(6):
        o[f"p_total_goals_exactly_{k}"] = M[tot == k].sum()
    o["p_home_by_1"], o["p_away_by_1"] = M[d == 1].sum(), M[d == -1].sum()
    return {k: float(v) for k, v in o.items()}


def top_scores(M: np.ndarray, n: int = 6) -> list:
    flat = np.argsort(M, axis=None)[::-1][:n]
    return [[int(a), int(b), round(float(M[a, b]), 3)] for a, b in zip(*np.unravel_index(flat, M.shape))]


# --------------------------------------------------------------------------- strength model
class StrengthModel:
    """Dixon-Coles attack/defence model, fitted on any per-team target (goals, xG, ...)."""

    def __init__(self, target: str = "goals", half_life: float = HALF_LIFE, ridge: float = RIDGE):
        self.target, self.half_life, self.ridge = target, half_life, ridge

    def fit(self, hist: pd.DataFrame, as_of: pd.Timestamp, rho: float | None = None) -> "StrengthModel":
        """hist: one row per team per match (team, opponent, is_home, kickoff_time, goals, target)."""
        h = hist[hist[self.target].notna()]
        self.teams = sorted(set(h.team) | set(h.opponent))
        idx = {t: k for k, t in enumerate(self.teams)}
        n, T = len(h), len(self.teams)
        X = np.zeros((n, 2 * T + 1))
        r = np.arange(n)
        X[r, h.team.map(idx).to_numpy()] = 1
        X[r, T + h.opponent.map(idx).to_numpy()] = 1
        X[:, -1] = h.is_home.to_numpy()
        age = (as_of - h.kickoff_time).dt.total_seconds().to_numpy() / 86400
        w = 0.5 ** (age / self.half_life)
        glm = PoissonRegressor(alpha=self.ridge, max_iter=500).fit(X, h[self.target].to_numpy(), sample_weight=w / w.mean())
        self.att = dict(zip(self.teams, glm.coef_[:T]))
        self.dfn = dict(zip(self.teams, glm.coef_[T:2 * T]))
        self.home, self.mu = float(glm.coef_[-1]), float(glm.intercept_)
        if rho is None:  # low-score correction from real goals
            g = h[h.is_home == 1].merge(h[h.is_home == 0][["match_key", "goals"]], on="match_key", suffixes=("", "_a"))
            lh = np.array([self.rates(a, b)[0] for a, b in zip(g.team, g.opponent)])
            la = np.array([self.rates(a, b)[1] for a, b in zip(g.team, g.opponent)])
            ag = (as_of - g.kickoff_time).dt.total_seconds().to_numpy() / 86400
            rho = fit_rho(g.goals.to_numpy(), g.goals_a.to_numpy(), lh, la, 0.5 ** (ag / self.half_life))
        self.rho = rho
        return self

    def rates(self, home: str, away: str) -> tuple[float, float]:
        a = lambda t: self.att.get(t, NEW_ATT)
        d = lambda t: self.dfn.get(t, NEW_DEF)
        return (math.exp(self.mu + self.home + a(home) + d(away)), math.exp(self.mu + a(away) + d(home)))

    def matrix(self, home: str, away: str) -> np.ndarray:
        return dc_matrix(*self.rates(home, away), self.rho)


class EloGoals:
    """log E[goals] = a + b * (own Elo - opponent Elo) + c * home."""

    def fit(self, rows: pd.DataFrame, rho: float) -> "EloGoals":
        self.glm = PoissonRegressor(alpha=1e-4, max_iter=500).fit(self._x(rows), rows.goals.to_numpy())
        self.rho = rho
        return self

    @staticmethod
    def _x(rows: pd.DataFrame) -> np.ndarray:
        return np.c_[(rows.t_elo - rows.o_elo).to_numpy() / 100, rows.is_home.to_numpy()]

    def rates_from_elo(self, eh: float, ea: float) -> tuple[float, float]:
        x = np.array([[(eh - ea) / 100, 1], [(ea - eh) / 100, 0]])
        lh, la = self.glm.predict(x)
        return float(lh), float(la)


# --------------------------------------------------------------------------- back-test
def result_index(hg, ag) -> np.ndarray:
    return np.where(hg > ag, 0, np.where(hg == ag, 1, 2))


def scores(probs: np.ndarray, res: np.ndarray, o25: np.ndarray, btts: np.ndarray, y_o25, y_btts) -> dict:
    """probs: n x 3 (home, draw, away)."""
    eps = 1e-9
    onehot = np.eye(3)[res]
    cum_p, cum_y = np.cumsum(probs, 1)[:, :2], np.cumsum(onehot, 1)[:, :2]
    ll = lambda p, y: float(-np.mean(y * np.log(p + eps) + (1 - y) * np.log(1 - p + eps)))
    return {"log_loss": round(float(-np.mean(np.log(probs[np.arange(len(res)), res] + eps))), 4),
            "rps": round(float(np.mean(np.sum((cum_p - cum_y) ** 2, 1) / 2)), 4),
            "brier": round(float(np.mean(np.sum((probs - onehot) ** 2, 1))), 4),
            "accuracy": round(float(np.mean(probs.argmax(1) == res)), 3),
            "over25_log_loss": round(ll(o25, y_o25), 4), "btts_log_loss": round(ll(btts, y_btts), 4)}


class MatchModels:
    def __init__(self, rich: bool):
        self.rich = rich
        self.alt = "xg" if rich else "shots"
        self.names = ["stats", "dixon_coles", self.alt, "elo"]

    def _prep(self, F: pd.DataFrame, cutoff=None) -> pd.DataFrame:
        F = F.copy()
        if self.rich:
            F["alt_target"] = F.xg
        else:  # pseudo-xG: shots on target times the league's goals per shot on target
            base = F if cutoff is None else F[F.kickoff_time < cutoff]
            F["alt_target"] = F.shots_on_target * base.goals.sum() / base.shots_on_target.sum()
        return F

    def _fit_all(self, F: pd.DataFrame, as_of: pd.Timestamp, stats_model, cols) -> dict:
        hist = F[F.kickoff_time < as_of]
        dc = StrengthModel("goals").fit(hist, as_of)
        alt = StrengthModel("alt_target").fit(hist, as_of, rho=dc.rho)
        elo = EloGoals().fit(hist[(hist.t_n_prior >= 3) & (hist.o_n_prior >= 3)], dc.rho)
        return {"dixon_coles": dc, self.alt: alt, "elo": elo, "stats": stats_model}

    def _matrices(self, fitted: dict, home, away, eh, ea, stats_rates) -> dict:
        out = {"dixon_coles": fitted["dixon_coles"].matrix(home, away),
               self.alt: fitted[self.alt].matrix(home, away),
               "elo": dc_matrix(*fitted["elo"].rates_from_elo(eh, ea), fitted["dixon_coles"].rho)}
        if stats_rates is not None:
            out["stats"] = dc_matrix(*stats_rates, fitted["dixon_coles"].rho)
        return out

    def walk_forward(self, F: pd.DataFrame, start, end, stats_pred: pd.Series) -> pd.DataFrame:
        """Weekly refits; returns one row per match with each model's matrix-derived probabilities."""
        Fp = self._prep(F, cutoff=start)
        games = Fp[(Fp.kickoff_time >= start) & (Fp.kickoff_time < end)]
        hg = games[games.is_home == 1].merge(
            games[games.is_home == 0][["match_key", "goals", "alt_target"]], on="match_key", suffixes=("", "_a"))
        if hg.empty:
            return pd.DataFrame()
        sp = stats_pred.reindex(games.index)
        rate = dict(zip(zip(games.match_key, games.is_home), sp))
        rows, week = [], pd.Timedelta(days=7)
        t = pd.Timestamp(start)
        while t < end:
            wk = hg[(hg.kickoff_time >= t) & (hg.kickoff_time < t + week)]
            if len(wk):
                fitted = self._fit_all(Fp, t, None, None)
                for g in wk.itertuples():
                    sr = (rate.get((g.match_key, 1)), rate.get((g.match_key, 0)))
                    mats = self._matrices(fitted, g.team, g.opponent, g.t_elo, g.o_elo,
                                          sr if None not in sr and not np.isnan(sr).any() else None)
                    rows.append({"match_key": g.match_key, "hg": g.goals, "ag": g.goals_a, "mats": mats})
            t += week
        return pd.DataFrame(rows)

    @staticmethod
    def _summ(M):
        i, j = np.indices(M.shape)
        return [M[i > j].sum(), M[i == j].sum(), M[i < j].sum(), M[i + j > 2.5].sum(), M[1:, 1:].sum()]

    def _evaluate(self, bt: pd.DataFrame, weights: dict | None = None) -> dict:
        res = result_index(bt.hg.to_numpy(), bt.ag.to_numpy())
        y_o25 = ((bt.hg + bt.ag) > 2.5).astype(float).to_numpy()
        y_btts = ((bt.hg > 0) & (bt.ag > 0)).astype(float).to_numpy()
        out = {}
        names = [m for m in self.names if all(m in x for x in bt.mats)]
        for m in names + (["blend"] if weights else []):
            mats = [self.blend(x, weights) if m == "blend" else x[m] for x in bt.mats]
            s = np.array([self._summ(M) for M in mats])
            out[m] = scores(s[:, :3], res, s[:, 3], s[:, 4], y_o25, y_btts)
        return out

    def blend(self, mats: dict, weights: dict) -> np.ndarray:
        M = sum(weights[m] * mats[m] for m in weights if m in mats)
        return M / M.sum()

    def fit_weights(self, bt: pd.DataFrame) -> dict:
        names = [m for m in self.names if all(m in x for x in bt.mats)]
        res = result_index(bt.hg.to_numpy(), bt.ag.to_numpy())
        y_o25 = ((bt.hg + bt.ag) > 2.5).to_numpy()
        S = {m: np.array([self._summ(x[m]) for x in bt.mats]) for m in names}

        def loss(z):
            w = np.exp(z) / np.exp(z).sum()
            p = sum(w[k] * S[m] for k, m in enumerate(names))
            l1 = -np.mean(np.log(p[np.arange(len(res)), res] + 1e-9))
            po = p[:, 3]
            l2 = -np.mean(np.where(y_o25, np.log(po + 1e-9), np.log(1 - po + 1e-9)))
            return l1 + 0.5 * l2

        z = optimize.minimize(loss, np.zeros(len(names)), method="Nelder-Mead").x
        w = np.exp(z) / np.exp(z).sum()
        # a few hundred matches is a small sample: shrink halfway toward equal weights
        w = 0.5 * w + 0.5 / len(names)
        return {m: round(float(x), 3) for m, x in zip(names, w)}

    def backtest(self, F: pd.DataFrame, val_pred: pd.Series, test_pred: pd.Series, current: str) -> dict:
        val_start, val_end = pd.Timestamp("2026-01-01", tz="UTC"), F[F.season == current].kickoff_time.min()
        test_end = F.kickoff_time.max() + pd.Timedelta(days=1)
        bt_val = self.walk_forward(F, val_start, val_end, val_pred)
        bt_test = self.walk_forward(F, val_end, test_end, test_pred)
        self.weights = self.fit_weights(bt_val)
        hh = F[F.is_home == 1][["match_key", "kickoff_time", "goals"]].merge(
            F[F.is_home == 0][["match_key", "goals"]].rename(columns={"goals": "opp_goals"}), on="match_key")
        train = hh[hh.kickoff_time < val_end]
        base = np.bincount(result_index(train.goals.to_numpy(), train.opp_goals.to_numpy()), minlength=3) / len(train)
        res = result_index(bt_test.hg.to_numpy(), bt_test.ag.to_numpy())
        o25 = np.full(len(res), ((train.goals + train.opp_goals) > 2.5).mean())
        btts = np.full(len(res), ((train.goals > 0) & (train.opp_goals > 0)).mean())
        base_scores = scores(np.tile(base, (len(res), 1)), res, o25, btts,
                             ((bt_test.hg + bt_test.ag) > 2.5).astype(float).to_numpy(),
                             ((bt_test.hg > 0) & (bt_test.ag > 0)).astype(float).to_numpy())
        rep = {"test_matches": int(len(bt_test)), "val_matches": int(len(bt_val)), "weights": self.weights,
               "test": {**self._evaluate(bt_test, self.weights), "base_rates": base_scores},
               "val": self._evaluate(bt_val, self.weights),
               "labels": {m: MODEL_LABELS[m] for m in self.names + ["blend"]}}
        rep["calibration"] = self._calibration(bt_test)
        return rep

    def _calibration(self, bt: pd.DataFrame) -> list:
        """Blend's home/draw/away probabilities in bands vs how often it happened (all outcomes pooled)."""
        res = result_index(bt.hg.to_numpy(), bt.ag.to_numpy())
        p = np.array([self._summ(self.blend(x, self.weights))[:3] for x in bt.mats])
        y = np.eye(3)[res]
        P, Y = p.ravel(), y.ravel()
        out = []
        for lo, hi in ((0, .2), (.2, .35), (.35, .5), (.5, .65), (.65, 1.01)):
            k = (P >= lo) & (P < hi)
            if k.sum():
                out.append({"band": f"{int(lo*100)}-{min(int(hi*100), 100)}%", "n": int(k.sum()),
                            "predicted": round(float(P[k].mean()), 3), "actual": round(float(Y[k].mean()), 3)})
        return out

    # ------------------------------------------------------------------- live
    def fit_live(self, F: pd.DataFrame) -> None:
        Fp = self._prep(F)
        self.live = self._fit_all(Fp, F.kickoff_time.max() + pd.Timedelta(hours=1), None, None)

    def predict(self, home: str, away: str, eh: float, ea: float, stats_rates) -> dict:
        mats = self._matrices(self.live, home, away, eh, ea, stats_rates)
        mats["blend"] = self.blend(mats, self.weights)
        return mats
