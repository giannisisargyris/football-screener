"""Match predictions for the Champions League, Europa League and Conference League.

A club plays only five to eight European matches before the knockouts, which is far too few
to rate it from European results alone. So the main model reads every 2026/27 match the
European clubs' domestic leagues have played as well (about 4,000 matches in 35 leagues) and
links the leagues through the European results:

  log(expected goals of A against B) = level of the competition + home advantage
        + attack(A) + defence(B)                     club strengths, shrunk toward their league
        + strength(league of A) - strength(league of B)
        + beta * (log coefficient(country of A) - log coefficient(country of B))

In a domestic match both clubs share a league, so the league terms cancel and only the club
terms are learnt; European matches then tell the model how leagues compare. The country's
UEFA coefficient is a prior for that comparison (beta is fitted, and each league's own term
corrects it). Recent matches count more (half-life HALF_LIFE days). Expected goals go through
a Dixon-Coles score matrix, and every goal market is read off that matrix.

A second model ("Europe only") uses the European matches alone, as a yardstick. Both are
back-tested walking forward one European week at a time, and the blend weights come from
that back-test (shrunk halfway to equal, since there are only a couple of hundred matches).

Usage: python3 src/model_europe.py    (after build_europe.py)
Writes output/<comp>/ model_report.json, predictions.csv, matchup_matrix.json, elo.json,
match_elo.csv in the same layout as model.py, so profiles.py can build the app data.
"""
from __future__ import annotations

import json
import math
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import optimize, sparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from europe import COMPS, COUNTRY_COEF, DOMESTIC  # noqa: E402
from match_models import dc_matrix, fit_rho, markets_from_matrix, result_index, scores, top_scores  # noqa: E402

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
PROC, OUT = ROOT / "data" / "processed", ROOT / "output"
HALF_LIFE = 150.0   # days
ALPHA = 3e-3        # ridge on club strengths (per training row); tuned on the walk-forward back-test
EURO_ONLY_ALPHA = 0.1
LEAGUE_ALPHA = 0.1  # ridge on league strengths around the coefficient prior
FREE_PEN = 1e-4     # competition levels, home advantage and the coefficient prior: barely shrunk
RATING_SCALE = 300.0  # strength rating = 1500 + RATING_SCALE * (log goal ratio vs an average European club)
GRID = 8
EURO = list(COMPS)


def poisson_fit(X, y, w, pen):
    """Weighted Poisson regression with a per-coefficient ridge penalty (intercept free), by L-BFGS.
    Minimises mean_w(mu - y log mu) + 1/2 sum(pen * b^2)."""
    W = w.sum()
    Xt = X.T.tocsr()

    def f(theta):
        b0, b = theta[0], theta[1:]
        eta = np.clip(b0 + X @ b, -10, 10)
        mu = np.exp(eta)
        g = w * (mu - y) / W
        return float(np.sum(w * (mu - y * eta)) / W + 0.5 * np.sum(pen * b * b)), np.concatenate([[g.sum()], Xt @ g + pen * b])

    theta0 = np.zeros(X.shape[1] + 1)
    theta0[0] = math.log(max(np.average(y, weights=w), 1e-3))
    res = optimize.minimize(f, theta0, jac=True, method="L-BFGS-B", options={"maxiter": 5000, "gtol": 1e-8})
    return float(res.x[0]), res.x[1:]


class Strength:
    """Poisson regression on goals with club, league, coefficient-prior, competition and home terms."""

    def __init__(self, europe_only: bool = False, alpha: float | None = None):
        self.europe_only = europe_only
        self.alpha = alpha if alpha is not None else EURO_ONLY_ALPHA if europe_only else ALPHA

    def _rows(self, m: pd.DataFrame) -> pd.DataFrame:
        h = pd.DataFrame({"att": m.home, "dfn": m.away, "att_l": m.home_league, "def_l": m.away_league,
                          "att_c": m.home_country, "def_c": m.away_country, "comp": m.comp, "home": 1, "y": m.hg, "date": m.date})
        a = pd.DataFrame({"att": m.away, "dfn": m.home, "att_l": m.away_league, "def_l": m.home_league,
                          "att_c": m.away_country, "def_c": m.home_country, "comp": m.comp, "home": 0, "y": m.ag, "date": m.date})
        return pd.concat([h, a], ignore_index=True)

    def _design(self, r: pd.DataFrame) -> np.ndarray:
        n = len(r)
        X = np.zeros((n, self.ncol))
        idx = np.arange(n)
        for col, table, sign, scale in (("att", self.ti, 1, 1.0), ("dfn", self.di, 1, 1.0)):
            j = r[col].map(table)
            ok = j.notna().to_numpy()
            X[idx[ok], j[ok].astype(int).to_numpy()] = sign * scale
        if not self.europe_only:
            for col, sign in (("att_l", 1), ("def_l", -1)):
                j = r[col].map(self.li)
                ok = j.notna().to_numpy()
                X[idx[ok], j[ok].astype(int).to_numpy()] += sign
            pa = r.att_c.map(lambda c: math.log(COUNTRY_COEF.get(c, 10)))
            pd_ = r.def_c.map(lambda c: math.log(COUNTRY_COEF.get(c, 10)))
            X[:, self.prior_col] = (pa - pd_).to_numpy()
        j = r.comp.map(self.ci)
        ok = j.notna().to_numpy()
        X[idx[ok], j[ok].astype(int).to_numpy()] = 1.0
        euro = r.comp.isin(EURO).to_numpy()
        X[:, self.home_dom] = r.home.to_numpy() * ~euro
        X[:, self.home_eur] = r.home.to_numpy() * euro
        return sparse.csr_matrix(X)

    def fit(self, m: pd.DataFrame, as_of: pd.Timestamp) -> "Strength":
        m = m[pd.to_datetime(m.date) < as_of.tz_localize(None)] if as_of.tzinfo else m[pd.to_datetime(m.date) < as_of]
        if self.europe_only:
            m = m[m.comp.isin(EURO)]
        self.empty = len(m) < 10
        if self.empty:  # nothing to learn from yet: average European rates
            self.ti, self.rho = {}, -0.05
            return self
        r = self._rows(m)
        teams = sorted(set(r.att))
        self.ti = {t: i for i, t in enumerate(teams)}
        self.di = {t: i + len(teams) for i, t in enumerate(teams)}
        k = 2 * len(teams)
        leagues = sorted(set(r.att_l)) if not self.europe_only else []
        self.li = {l: k + i for i, l in enumerate(leagues)}
        k += len(leagues)
        self.prior_col = k
        k += 1
        comps = sorted(set(r.comp))
        self.ci = {c: k + i for i, c in enumerate(comps)}
        k += len(comps)
        self.home_dom, self.home_eur = k, k + 1
        self.ncol = k + 2
        X = self._design(r)
        age = (as_of.tz_localize(None) if as_of.tzinfo else as_of) - pd.to_datetime(r.date)
        w = 0.5 ** (age.dt.days.to_numpy() / HALF_LIFE)
        pen = np.full(self.ncol, self.alpha)
        pen[list(self.li.values())] = LEAGUE_ALPHA
        pen[self.prior_col:] = self.alpha * FREE_PEN
        self.b0, self.coef = poisson_fit(X, r.y.to_numpy(float), w / w.mean(), pen)
        lam = np.exp(self.b0 + X @ self.coef)
        hmask = r.home.to_numpy() == 1
        self.rho = fit_rho(r.y.to_numpy()[hmask], r.y.to_numpy()[~hmask], lam[hmask], lam[~hmask], w[hmask])
        return self

    def rates(self, home: str, away: str, comp: str, meta: dict) -> tuple[float, float]:
        def row(att, dfn, is_home):
            ma, md = meta[att], meta[dfn]
            return {"att": att, "dfn": dfn, "att_l": ma["league"], "def_l": md["league"], "att_c": ma["country"],
                    "def_c": md["country"], "comp": comp, "home": is_home}
        r = pd.DataFrame([row(home, away, 1), row(away, home, 0)])
        lam = np.exp(self.b0 + self._design(r) @ self.coef)
        return float(lam[0]), float(lam[1])

    def matrix(self, home, away, comp, meta) -> np.ndarray:
        return dc_matrix(*self.rates(home, away, comp, meta), self.rho)

    def net(self, team: str, meta: dict) -> float:
        """Log goal ratio a club would expect against a club whose terms are all zero."""
        c = self.coef
        a = c[self.ti[team]] if team in self.ti else 0.0
        d = c[self.di[team]] if team in self.di else 0.0
        q = a - d
        if not self.europe_only:
            lg = meta[team]["league"]
            s = c[self.li[lg]] if lg in self.li else 0.0
            q += 2 * s + 2 * c[self.prior_col] * math.log(COUNTRY_COEF.get(meta[team]["country"], 10))
        return float(q)


def team_meta(m: pd.DataFrame) -> dict:
    meta = {}
    for side in ("home", "away"):
        for t, l, c in zip(m[side], m[f"{side}_league"], m[f"{side}_country"]):
            meta[t] = {"league": l, "country": c}
    return meta


def summ(M):
    i, j = np.indices(M.shape)
    return [M[i > j].sum(), M[i == j].sum(), M[i < j].sum(), M[i + j > 2.5].sum(), M[1:, 1:].sum()]


def backtest(m: pd.DataFrame, meta: dict) -> tuple[dict, dict, pd.DataFrame]:
    """Walk forward one European week at a time: refit on everything before the week's Monday."""
    eu = m[m.comp.isin(EURO)].copy()
    d = pd.to_datetime(eu.date)
    eu["week"] = (d - pd.to_timedelta(d.dt.weekday, unit="D")).dt.normalize()
    rows, ratings = [], {}
    for wk, g in eu.groupby("week"):
        fits = {"strength": Strength().fit(m, wk), "europe_only": Strength(europe_only=True).fit(m, wk)}
        teams = sorted(set(eu.home) | set(eu.away))
        ratings[wk] = {t: fits["strength"].net(t, meta) for t in teams}
        for x in g.itertuples():
            mats = {}
            for k, f in fits.items():
                if k == "europe_only" and (x.home not in f.ti or x.away not in f.ti):
                    M = dc_matrix(1.45, 1.2, f.rho)  # club's first European match: average rates
                else:
                    M = f.matrix(x.home, x.away, x.comp, meta)
                mats[k] = M
            rows.append({"date": x.date, "comp": x.comp, "home": x.home, "away": x.away, "hg": x.hg, "ag": x.ag,
                         "week": wk, "mats": mats})
    bt = pd.DataFrame(rows)
    names = ["strength", "europe_only"]
    res = result_index(bt.hg.to_numpy(), bt.ag.to_numpy())
    y_o25 = ((bt.hg + bt.ag) > 2.5).astype(float).to_numpy()
    S = {k: np.array([summ(x[k]) for x in bt.mats]) for k in names}

    # blend weight by grid search on 1X2 + over 2.5 log-loss, shrunk halfway to equal
    best, bw = 1e9, 0.5
    for w in np.linspace(0, 1, 21):
        p = w * S["strength"] + (1 - w) * S["europe_only"]
        l = -np.mean(np.log(p[np.arange(len(res)), res] + 1e-9)) - 0.5 * np.mean(
            np.where(y_o25 == 1, np.log(p[:, 3] + 1e-9), np.log(1 - p[:, 3] + 1e-9)))
        if l < best:
            best, bw = l, w
    w = 0.5 * bw + 0.25
    weights = {"strength": round(float(w), 3), "europe_only": round(float(1 - w), 3)}
    S["blend"] = weights["strength"] * S["strength"] + weights["europe_only"] * S["europe_only"]
    test = {k: scores(S[k][:, :3], res, S[k][:, 3], S[k][:, 4], y_o25, ((bt.hg > 0) & (bt.ag > 0)).astype(float).to_numpy())
            for k in S}
    # base rates: what European matches did before each week
    base = []
    for x in bt.itertuples():
        prev = eu[pd.to_datetime(eu.date) < x.week]
        prev = prev if len(prev) >= 30 else m[pd.to_datetime(m.date) < x.week]
        r = np.bincount(result_index(prev.hg.to_numpy(), prev.ag.to_numpy()), minlength=3) / len(prev)
        base.append([*r, ((prev.hg + prev.ag) > 2.5).mean(), ((prev.hg > 0) & (prev.ag > 0)).mean()])
    base = np.array(base)
    test["base_rates"] = scores(base[:, :3], res, base[:, 3], base[:, 4], y_o25, ((bt.hg > 0) & (bt.ag > 0)).astype(float).to_numpy())
    P, Y = S["blend"][:, :3].ravel(), np.eye(3)[res].ravel()
    cal = []
    for lo, hi in ((0, .2), (.2, .35), (.35, .5), (.5, .65), (.65, 1.01)):
        k = (P >= lo) & (P < hi)
        if k.sum():
            cal.append({"band": f"{int(lo*100)}-{min(int(hi*100), 100)}%", "n": int(k.sum()),
                        "predicted": round(float(P[k].mean()), 3), "actual": round(float(Y[k].mean()), 3)})
    per_comp = {}
    for ck in EURO:
        k = (bt.comp == ck).to_numpy()
        if k.sum():
            per_comp[ck] = {n: scores(S[n][k, :3], res[k], S[n][k, 3], S[n][k, 4], y_o25[k],
                                      ((bt.hg[k] > 0) & (bt.ag[k] > 0)).astype(float).to_numpy())
                            for n in ("blend", "europe_only")}
            per_comp[ck]["matches"] = int(k.sum())
    report = {"test_matches": int(len(bt)), "weights": weights, "test": test, "calibration": cal, "per_comp": per_comp,
              "labels": {"strength": "Club strength", "europe_only": "Europe only", "blend": "Blend"},
              "half_life_days": HALF_LIFE}
    return report, ratings, bt


def main() -> None:
    m = pd.read_csv(PROC / "europe" / "all_matches.csv")
    meta = team_meta(m)
    report, ratings, bt = backtest(m, meta)
    now = pd.Timestamp.now("UTC").tz_localize(None).normalize() + pd.Timedelta(days=1)
    live = {"strength": Strength().fit(m, now), "europe_only": Strength(europe_only=True).fit(m, now)}
    W = report["weights"]
    s = live["strength"]
    report["strength_fit"] = {"beta_coefficient_prior": round(float(s.coef[s.prior_col]), 3),
                              "home_advantage_europe": round(float(math.exp(s.coef[s.home_eur])), 3),
                              "home_advantage_domestic": round(float(math.exp(s.coef[s.home_dom])), 3),
                              "rho": round(s.rho, 3), "matches": int(len(m)), "european_matches": int(m.comp.isin(EURO).sum()),
                              "leagues": int(m.comp.nunique() - len(EURO))}
    euro_teams = sorted(set(m[m.comp.isin(EURO)].home) | set(m[m.comp.isin(EURO)].away))
    avg_net = float(np.mean([s.net(t, meta) for t in euro_teams]))
    # league strength table (how the model compares leagues): average net strength of its clubs
    lg_net = {}
    for t, md in meta.items():
        lg_net.setdefault(md["league"], []).append(s.net(t, meta))
    report["league_strength"] = sorted(([DOMESTIC.get(l, l), round(1500 + RATING_SCALE * (float(np.mean(v)) - avg_net)), len(v),
                                         sum(1 for t in euro_teams if meta[t]["league"] == l)]
                                        for l, v in lg_net.items() if not l.startswith("solo:")), key=lambda x: -x[1])

    def mats_for(h, a, comp):
        out = {}
        for k, f in live.items():
            if k == "europe_only" and (h not in f.ti or a not in f.ti):
                out[k] = dc_matrix(1.45, 1.2, f.rho)
            else:
                out[k] = f.matrix(h, a, comp, meta)
        M = W["strength"] * out["strength"] + W["europe_only"] * out["europe_only"]
        out["blend"] = M / M.sum()
        return out

    rating = lambda q: round(1500 + RATING_SCALE * (q - avg_net), 1)
    # pre-match ratings for every European match, from the walk-forward fits
    week_avg = {wk: float(np.mean(list(r.values()))) for wk, r in ratings.items()}

    for ck, c in COMPS.items():
        out = OUT / ck
        out.mkdir(parents=True, exist_ok=True)
        teams = pd.read_csv(PROC / ck / "teams.csv")
        fixtures = pd.read_csv(PROC / ck / "fixtures.csv")
        for t in teams.team_key:
            meta.setdefault(t, {"league": f"solo:{t}", "country": "AND"})
        (out / "model_report.json").write_text(json.dumps({**report, "comp": ck, "comp_name": c["name"]}, indent=1))
        (out / "elo.json").write_text(json.dumps({t: rating(s.net(t, meta)) for t in teams.team_key}, indent=1))
        rows = []
        for x in bt[bt.comp == ck].itertuples():
            wk = x.week
            for t, o in ((x.home, x.away), (x.away, x.home)):
                rows.append({"match_key": f"{x.date}_{x.home}_{x.away}", "team": t, "opponent": o,
                             "elo_pre": round(1500 + RATING_SCALE * (ratings[wk][t] - week_avg[wk]), 1),
                             "opp_elo_pre": round(1500 + RATING_SCALE * (ratings[wk][o] - week_avg[wk]), 1)})
        pd.DataFrame(rows).to_csv(out / "match_elo.csv", index=False)

        def block(h, a):
            mats = mats_for(h, a, ck)
            mk = markets_from_matrix(mats["blend"])
            models = {}
            for k in ("blend", "strength", "europe_only"):
                q = markets_from_matrix(mats[k])
                models[k] = [round(q[x], 2) for x in ("p_home_win", "p_draw", "p_away_win", "p_total_goals_over_2.5",
                                                       "p_btts", "xg_home", "xg_away")]
            return mk, mats["blend"], models

        kt = pd.to_datetime(fixtures.kickoff_time, utc=True, format="mixed")
        nowu = pd.Timestamp.now("UTC")
        upcoming = fixtures[(kt >= nowu - pd.Timedelta(hours=3)) & (kt <= nowu + pd.Timedelta(days=9))]
        if upcoming.empty and (kt >= nowu).any():
            # winter break: take the 9 days from the next fixture instead
            start = kt[kt >= nowu].min()
            upcoming = fixtures[(kt >= start) & (kt <= start + pd.Timedelta(days=9))]
        preds = []
        for fx in upcoming.itertuples():
            mk, M, models = block(fx.home_key, fx.away_key)
            r = {"match_key": fx.match_key, "gameweek": fx.gameweek, "kickoff_time": fx.kickoff_time,
                 "home_key": fx.home_key, "away_key": fx.away_key, "home_name": fx.home_name, "away_name": fx.away_name,
                 "home_goals": round(mk["xg_home"], 2), "away_goals": round(mk["xg_away"], 2)}
            r.update({k: round(v, 4) for k, v in mk.items()})
            for k, v in models.items():
                for name, val in zip(("home_win", "draw", "away_win", "over_2.5", "btts", "xg_home", "xg_away"), v):
                    r[f"m_{k}_{name}"] = val
            r["top_scores"] = json.dumps(top_scores(M))
            r["score_grid"] = json.dumps(np.rint(M[:GRID, :GRID] * 1e4).astype(int).tolist())
            preds.append(r)
        pd.DataFrame(preds).to_csv(out / "predictions.csv", index=False)

        matrix = {}
        keys = teams.team_key.tolist()
        for h in keys:
            for a in keys:
                if h == a:
                    continue
                mk, M, models = block(h, a)
                matrix[f"{h}|{a}"] = {
                    "home": {"is_home": 1, "goals": round(mk["xg_home"], 2)}, "away": {"is_home": 0, "goals": round(mk["xg_away"], 2)},
                    "p": {k: round(mk[k], 4) for k in ("p_home_win", "p_draw", "p_away_win", "p_btts", "p_total_goals_over_2.5")},
                    "models": models, "top_scores": top_scores(M), "grid": np.rint(M[:GRID, :GRID] * 1e4).astype(int).tolist()}
        (out / "matchup_matrix.json").write_text(json.dumps(matrix))
        print(f"{c['name']}: {len(preds)} upcoming fixtures, {len(matrix)} matchups")
    T = report["test"]
    print(json.dumps({k: {x: T[k][x] for x in ("log_loss", "rps", "accuracy", "over25_log_loss")} for k in T}, indent=1))
    print("weights", W, "fit", report["strength_fit"])
    print("top leagues", report["league_strength"][:12])


if __name__ == "__main__":
    main()
