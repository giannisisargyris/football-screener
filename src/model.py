"""Per-match team stat prediction.

Pipeline
  1. Walk every match in date order and, for each team, keep exponentially weighted
     averages of what it produced ("for") and conceded ("against") for a set of stats,
     plus a results-based Elo rating. Features for a match use only data from before
     kickoff, so there is no leakage.
  2. For each target, fit a Poisson GLM and a Poisson gradient-boosting model,
     pick the better one on a 2025/26 hold-out, then report a clean test on the
     2026/27 season so far, and refit on everything for the live predictions.
  3. Possession is a ridge regression, normalised so both teams sum to 100.
     Total passes is a Poisson GLM that takes possession as an input, so you can
     ask "how many passes if Arsenal have 62%?" (see passes_curve in the outputs).
  4. Count stats get a negative-binomial spread fitted on hold-out residuals, which
     turns expected values into over/under probabilities for common betting lines.

Outputs (output/):
  model_report.json       hold-out accuracy per target vs naive baselines
  predictions.csv         upcoming fixtures: expected stats + line probabilities
  matchup_matrix.json     model expectations for every home/away pairing (screener)
"""
from __future__ import annotations

import json
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import PoissonRegressor, Ridge
from sklearn.metrics import mean_poisson_deviance
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from match_models import MatchModels, markets_from_matrix, top_scores

warnings.filterwarnings("ignore", category=UserWarning)

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data" / "processed"
OUT = ROOT / "output"
CURRENT_SEASON = "2026-2027"

FEAT_STATS = ["goals", "xg", "possession", "shots", "shots_on_target", "corners", "fouls",
              "yellow_cards", "tackles_won", "passes", "touches_opp_box", "big_chances"]
COUNT_TARGETS = ["goals", "corners", "fouls", "tackles_won", "yellow_cards", "cards",
                 "shots_on_target"]
RICH = True  # Premier League: xG, possession, passes and tackles available
BASIC_FEAT_STATS = ["goals", "shots", "shots_on_target", "corners", "fouls", "yellow_cards"]
BASIC_COUNT_TARGETS = ["goals", "corners", "fouls", "yellow_cards", "cards", "shots_on_target", "shots"]


def configure(league: str = "epl") -> None:
    """Point the module at one league's tables and pick the stats that league has."""
    global PROC, OUT, FEAT_STATS, COUNT_TARGETS, RICH
    if league == "epl":
        return
    PROC, OUT = ROOT / "data" / "processed" / league, ROOT / "output" / league
    FEAT_STATS, COUNT_TARGETS, RICH = BASIC_FEAT_STATS, BASIC_COUNT_TARGETS, False


DECAY = 0.9          # weight multiplier per older match (~6.5-match half-life)
SEASON_DECAY = 0.5   # extra down-weighting of last season's matches at a season change
PRIOR_N = 2.0        # pseudo-matches of league average mixed into every team's average
NEW_TEAM_ELO = 1420.0
LINES = {
    "goals": [0.5, 1.5, 2.5, 3.5], "corners": [3.5, 4.5, 5.5, 6.5],
    "fouls": [9.5, 10.5, 11.5, 12.5], "tackles_won": [11.5, 13.5, 15.5],
    "yellow_cards": [0.5, 1.5, 2.5], "cards": [0.5, 1.5, 2.5], "shots_on_target": [2.5, 3.5, 4.5, 5.5],
    "shots": [9.5, 11.5, 13.5],
}
TOTAL_LINES = {
    "goals": [1.5, 2.5, 3.5], "corners": [8.5, 9.5, 10.5, 11.5], "fouls": [20.5, 22.5, 24.5],
    "yellow_cards": [2.5, 3.5, 4.5, 5.5], "cards": [2.5, 3.5, 4.5, 5.5], "shots_on_target": [6.5, 7.5, 8.5, 9.5],
    "tackles_won": [25.5, 27.5, 29.5], "shots": [21.5, 23.5, 25.5],
}


# --------------------------------------------------------------------------- features
class TeamState:
    def __init__(self, prior_for: dict, prior_against: dict, elo: float):
        self.w = 0.0
        self.sf = {s: 0.0 for s in FEAT_STATS}
        self.sa = {s: 0.0 for s in FEAT_STATS}
        self.prior_for, self.prior_against = prior_for, prior_against
        self.elo = elo
        self.n = 0
        self.season = None

    def snapshot(self) -> dict:
        d = {}
        for s in FEAT_STATS:
            d[f"for_{s}"] = (self.sf[s] + PRIOR_N * self.prior_for[s]) / (self.w + PRIOR_N)
            d[f"ag_{s}"] = (self.sa[s] + PRIOR_N * self.prior_against[s]) / (self.w + PRIOR_N)
        d["elo"], d["n_prior"] = self.elo, self.n
        return d

    def update(self, row: pd.Series, season: str) -> None:
        if self.season is not None and season != self.season:
            self.w *= SEASON_DECAY
            for s in FEAT_STATS:
                self.sf[s] *= SEASON_DECAY
                self.sa[s] *= SEASON_DECAY
        self.season = season
        self.w = self.w * DECAY + 1
        for s in FEAT_STATS:
            self.sf[s] = self.sf[s] * DECAY + row[s]
            self.sa[s] = self.sa[s] * DECAY + row[f"opp_{s}"]
        self.n += 1


def elo_update(h: TeamState, a: TeamState, hg: int, ag: int, k: float = 22.0, hfa: float = 55.0):
    exp_h = 1 / (1 + 10 ** ((a.elo - h.elo - hfa) / 400))
    res = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
    mult = math.log(abs(hg - ag) + 1) + 1 if hg != ag else 1.0
    delta = k * mult * (res - exp_h)
    h.elo += delta
    a.elo -= delta


def build_features(long: pd.DataFrame):
    """Return (feature rows for every played team-match, final state per team)."""
    long = long.copy()
    long["kickoff_time"] = pd.to_datetime(long["kickoff_time"], utc=True)
    long = long.sort_values(["kickoff_time", "match_key", "is_home"], ascending=[True, True, False])
    league_for = long[FEAT_STATS].mean().to_dict()
    league_ag = {s: long[f"opp_{s}"].mean() for s in FEAT_STATS}
    # promoted / new clubs: use what newly promoted clubs actually did in their first matches
    states: dict[str, TeamState] = {}
    first_season = long.season.min()
    feats = []
    for mk, g in long.groupby("match_key", sort=False):
        g = g.sort_values("is_home", ascending=False)
        h_row, a_row = g.iloc[0], g.iloc[1]
        season = h_row.season
        for r in (h_row, a_row):
            if r.team not in states:
                elo = 1500.0 if season == first_season else NEW_TEAM_ELO
                states[r.team] = TeamState(league_for, league_ag, elo)
            st = states[r.team]
            if st.season is not None and st.season != season:
                st.elo = 1500 + 0.8 * (st.elo - 1500)  # regress to mean between seasons
        sh, sa = states[h_row.team].snapshot(), states[a_row.team].snapshot()
        for r, me, op in ((h_row, sh, sa), (a_row, sa, sh)):
            f = {"match_key": mk, "season": season, "kickoff_time": r.kickoff_time,
                 "team": r.team, "opponent": r.opponent, "is_home": r.is_home}
            f.update({f"t_{k}": v for k, v in me.items()})
            f.update({f"o_{k}": v for k, v in op.items()})
            feats.append(f)
        elo_update(states[h_row.team], states[a_row.team], int(h_row.goals), int(a_row.goals))
        states[h_row.team].update(h_row, season)
        states[a_row.team].update(a_row, season)
    F = pd.DataFrame(feats)
    F["elo_diff"] = F.t_elo - F.o_elo
    tgt = long[["match_key", "team"] + FEAT_STATS + ["red_cards"]].copy()
    tgt["cards"] = tgt.yellow_cards + tgt.red_cards
    F = F.merge(tgt, on=["match_key", "team"], suffixes=("", "_y"))
    return F, states


def fixture_features(home: str, away: str, states: dict, season: str = CURRENT_SEASON) -> pd.DataFrame:
    out = []
    for team, opp, is_home in ((home, away, 1), (away, home, 0)):
        me, op = states[team].snapshot(), states[opp].snapshot()
        for snap, st in ((me, states[team]), (op, states[opp])):
            if st.season != season:  # apply between-season regression for teams not yet played
                snap["elo"] = 1500 + 0.8 * (snap["elo"] - 1500)
        f = {"team": team, "opponent": opp, "is_home": is_home}
        f.update({f"t_{k}": v for k, v in me.items()})
        f.update({f"o_{k}": v for k, v in op.items()})
        out.append(f)
    F = pd.DataFrame(out)
    F["elo_diff"] = F.t_elo - F.o_elo
    return F


def feature_cols(F: pd.DataFrame) -> list[str]:
    return [c for c in F.columns if c.startswith(("t_for", "t_ag", "o_for", "o_ag"))] + \
        ["t_elo", "o_elo", "elo_diff", "is_home"]


PASS_COLS = ["possession", "t_for_passes", "t_for_possession", "o_ag_passes", "o_for_tackles_won",
             "o_for_possession", "is_home", "elo_diff"]


# --------------------------------------------------------------------------- models
class Blend:
    """Average of the Poisson GLM and Poisson gradient boosting."""
    def __init__(self, target):
        self.ms = [make_model("glm", target), make_model("gbm", target)]

    def fit(self, X, y):
        for m in self.ms:
            m.fit(X, y)
        return self

    def predict(self, X):
        return np.mean([m.predict(X) for m in self.ms], axis=0)


def make_model(kind: str, target: str):
    if kind == "blend":
        return Blend(target)
    if target == "possession":
        return make_pipeline(StandardScaler(), Ridge(alpha=10.0))
    if kind == "glm":
        return make_pipeline(StandardScaler(), PoissonRegressor(alpha=0.05, max_iter=1000))
    return HistGradientBoostingRegressor(loss="poisson", max_iter=200, learning_rate=0.04,
                                         max_depth=3, min_samples_leaf=40, l2_regularization=1.0)


def nb_alpha(y: np.ndarray, mu: np.ndarray) -> float:
    return float(max(0.0, np.mean(((y - mu) ** 2 - mu) / mu ** 2)))


def nb_pmf(mu: float, alpha: float, kmax: int = 60) -> np.ndarray:
    k = np.arange(kmax + 1)
    if alpha < 1e-4:
        p = sps.poisson.pmf(k, mu)
    else:
        r = 1 / alpha
        p = sps.nbinom.pmf(k, r, r / (r + mu))
    return p / p.sum()


def over_prob(pmf: np.ndarray, line: float) -> float:
    return float(pmf[int(math.floor(line)) + 1:].sum())


def mae(a, b) -> float:
    return float(np.mean(np.abs(np.asarray(a) - np.asarray(b))))


def normalise_possession(df: pd.DataFrame, col: str = "possession") -> pd.Series:
    other = df.groupby("match_key")[col].transform("sum") - df[col]
    return 50 + (df[col] - other) / 2


class StatModels:
    def __init__(self):
        self.models, self.kind, self.alpha, self.report = {}, {}, {}, {}

    def fit_eval(self, F: pd.DataFrame) -> None:
        X = feature_cols(F)
        ok = F[(F.t_n_prior >= 3) & (F.o_n_prior >= 3)]
        val_train = ok[(ok.season < "2025-2026") | ((ok.season == "2025-2026") & (ok.kickoff_time < "2026-01-01"))]
        val = ok[(ok.season == "2025-2026") & (ok.kickoff_time >= "2026-01-01")]
        test_train = ok[ok.season < CURRENT_SEASON]
        test = F[F.season == CURRENT_SEASON]
        for target in COUNT_TARGETS + (["possession"] if RICH else []):
            kinds = ["ridge"] if target == "possession" else ["glm", "gbm", "blend"]
            scores = {}
            for kind in kinds:
                m = make_model(kind, target).fit(val_train[X], val_train[target])
                p = m.predict(val[X])
                # pick by Poisson deviance (rewards calibrated means, which the odds
                # comparison needs); MAE is reported alongside
                crit = mae(val[target], p) if target == "possession" else \
                    mean_poisson_deviance(val[target], np.clip(p, 1e-3, None))
                scores[kind] = (crit, p, mae(val[target], p))
            best = min(scores, key=lambda k: scores[k][0])
            self.kind[target] = best
            if target != "possession":
                self.alpha[target] = nb_alpha(val[target].to_numpy(), scores[best][1])
            # clean test on this season
            m = make_model(best, target).fit(test_train[X], test_train[target])
            p = m.predict(test[X])
            if target == "possession":
                tmp = test[["match_key"]].assign(possession=p)
                p = normalise_possession(tmp).to_numpy()
            self.test_pred = getattr(self, "test_pred", {})
            self.test_pred[target] = p
            base_team = test[f"t_for_{target}"] if f"t_for_{target}" in test else \
                test.t_for_yellow_cards
            self.report[target] = {
                "model": best, "val_mae": {k: round(v[2], 3) for k, v in scores.items()},
                "test_rows": int(len(test)), "test_mae": round(mae(test[target], p), 3),
                "baseline_team_average_mae": round(mae(test[target], base_team), 3),
                "baseline_league_average_mae": round(mae(test[target], np.full(len(test), test_train[target].mean())), 3),
                "test_mean_actual": round(float(test[target].mean()), 2),
                "test_mean_pred": round(float(np.mean(p)), 2),
                "nb_alpha": round(self.alpha.get(target, 0.0), 4),
            }
            self.models[target] = make_model(best, target).fit(ok[X], ok[target])
        self.features = X
        # 1X2 calibration on this season: log-loss vs always predicting base rates
        t = test[["match_key", "is_home", "goals"]].assign(pg=self.test_pred["goals"])
        h = t[t.is_home == 1].merge(t[t.is_home == 0], on="match_key", suffixes=("", "_a"))
        ll, outcome = [], []
        for r in h.itertuples():
            j = np.outer(nb_pmf(r.pg, 0, 15), nb_pmf(r.pg_a, 0, 15))
            pr = [np.tril(j, -1).sum(), np.trace(j), np.triu(j, 1).sum()]
            res = 0 if r.goals > r.goals_a else 1 if r.goals == r.goals_a else 2
            ll.append(-math.log(pr[res]))
            outcome.append(res)
        base = np.bincount(outcome, minlength=3) / len(outcome)
        self.report["result_1x2"] = {"test_matches": len(h), "log_loss": round(float(np.mean(ll)), 4),
                                     "base_rate_log_loss": round(float(-np.mean(np.log(base[outcome]))), 4)}

        if not RICH:
            return
        # passes conditioned on possession
        pm = make_pipeline(StandardScaler(), PoissonRegressor(alpha=0.01, max_iter=1000))
        pm.fit(test_train[PASS_COLS], test_train["passes"])
        p_actual = pm.predict(test[PASS_COLS])
        poss_pred = normalise_possession(test[["match_key"]].assign(
            possession=make_model("ridge", "possession").fit(test_train[X], test_train.possession).predict(test[X])))
        p_pred = pm.predict(test[PASS_COLS].assign(possession=poss_pred.to_numpy()))
        self.report["passes"] = {
            "model": "glm | possession", "test_rows": int(len(test)),
            "test_mae_given_actual_possession": round(mae(test.passes, p_actual), 1),
            "test_mae_given_predicted_possession": round(mae(test.passes, p_pred), 1),
            "baseline_team_average_mae": round(mae(test.passes, test.t_for_passes), 1),
            "test_mean_actual": round(float(test.passes.mean()), 1),
        }
        self.pass_model = make_pipeline(StandardScaler(), PoissonRegressor(alpha=0.01, max_iter=1000))
        self.pass_model.fit(ok[PASS_COLS], ok["passes"])

    def passes_curve(self, row: pd.Series) -> dict:
        """log(passes) = a + b * possession, for this team in this fixture."""
        sc, glm = self.pass_model[0], self.pass_model[1]
        x = row[PASS_COLS].astype(float).to_numpy()
        z = (x - sc.mean_) / sc.scale_
        b = glm.coef_[0] / sc.scale_[0]
        eta_wo = glm.intercept_ + float(np.dot(glm.coef_[1:], z[1:])) - glm.coef_[0] * sc.mean_[0] / sc.scale_[0]
        return {"a": round(float(eta_wo), 5), "b": round(float(b), 6)}

    def predict_fixture(self, Ff: pd.DataFrame) -> list[dict]:
        X = Ff[self.features]
        if RICH:
            poss = self.models["possession"].predict(X)
            poss = 50 + (poss - poss[::-1]) / 2
        res = []
        for i in range(2):
            r = {"team": Ff.team.iloc[i], "is_home": int(Ff.is_home.iloc[i])}
            if RICH:
                r["possession"] = round(float(poss[i]), 1)
            for t in COUNT_TARGETS:
                r[t] = float(self.models[t].predict(X.iloc[[i]])[0])
            r["cards"] = max(r["cards"], r["yellow_cards"] + 0.02)  # cards include yellows
            if not RICH:
                res.append(r)
                continue
            row = Ff.iloc[i].copy()
            row["possession"] = poss[i]
            r["passes"] = float(self.pass_model.predict(pd.DataFrame([row[PASS_COLS]]).astype(float))[0])
            r["passes_curve"] = self.passes_curve(row)
            res.append(r)
        return res


def markets(h: dict, a: dict, alpha: dict) -> dict:
    out = {}
    gh, ga = nb_pmf(h["goals"], 0, 15), nb_pmf(a["goals"], 0, 15)
    joint = np.outer(gh, ga)
    out["p_home_win"] = float(np.tril(joint, -1).sum())
    out["p_draw"] = float(np.trace(joint))
    out["p_away_win"] = float(np.triu(joint, 1).sum())
    out["p_btts"] = float((1 - gh[0]) * (1 - ga[0]))
    for t in COUNT_TARGETS:
        ph, pa = nb_pmf(h[t], alpha.get(t, 0)), nb_pmf(a[t], alpha.get(t, 0))
        tot = np.convolve(ph, pa)
        for side, pm in (("home", ph), ("away", pa)):
            for ln in LINES.get(t, []):
                out[f"p_{side}_{t}_over_{ln}"] = over_prob(pm, ln)
        for ln in TOTAL_LINES.get(t, []):
            out[f"p_total_{t}_over_{ln}"] = over_prob(tot, ln)
    return {k: round(v, 4) for k, v in out.items()}


GRID = 8  # score grid sent to the app: 0..7 goals per side


def match_block(mm: MatchModels, Ff: pd.DataFrame, h: dict, a: dict) -> tuple[dict, dict]:
    """Blend markets + per-model summaries + score grid for one fixture."""
    mats = mm.predict(Ff.team.iloc[0], Ff.team.iloc[1], float(Ff.t_elo.iloc[0]), float(Ff.t_elo.iloc[1]),
                      (h["goals"], a["goals"]))
    blend = markets_from_matrix(mats["blend"])
    models = {}
    for m, M in mats.items():
        k = markets_from_matrix(M)
        models[m] = [round(k[x], 2) for x in ("p_home_win", "p_draw", "p_away_win", "p_total_goals_over_2.5",
                                              "p_btts", "xg_home", "xg_away")]
    extra = {"models": models, "top_scores": top_scores(mats["blend"]),
             "grid": np.rint(mats["blend"][:GRID, :GRID] * 1e4).astype(int).tolist()}
    return blend, extra


def main(league: str = "epl") -> None:
    configure(league)
    OUT.mkdir(parents=True, exist_ok=True)
    long = pd.read_csv(PROC / "team_matches.csv")
    if "has_stats" in long:
        long = long[long.has_stats]
    fixtures = pd.read_csv(PROC / "fixtures.csv")
    teams = pd.read_csv(PROC / "teams.csv")
    F, states = build_features(long)
    F[["match_key", "kickoff_time", "team", "opponent", "t_elo", "o_elo"]].rename(
        columns={"t_elo": "elo_pre", "o_elo": "opp_elo_pre"}).to_csv(OUT / "match_elo.csv", index=False)
    sm = StatModels()
    sm.fit_eval(F)
    # match outcome models: walk-forward back-test, blend weights, then live fits
    X = sm.features
    ok = F[(F.t_n_prior >= 3) & (F.o_n_prior >= 3)]
    val_train = ok[(ok.season < "2025-2026") | ((ok.season == "2025-2026") & (ok.kickoff_time < "2026-01-01"))]
    val_mask = (F.kickoff_time >= "2026-01-01") & (F.season < CURRENT_SEASON)
    gm = make_model(sm.kind["goals"], "goals").fit(val_train[X], val_train.goals)
    val_pred = pd.Series(gm.predict(F.loc[val_mask, X]), index=F.index[val_mask])
    test_pred = pd.Series(sm.test_pred["goals"], index=F.index[F.season == CURRENT_SEASON])
    mm = MatchModels(RICH)
    sm.report["match_models"] = mm.backtest(F, val_pred, test_pred, CURRENT_SEASON)
    mm.fit_live(F)
    (OUT / "model_report.json").write_text(json.dumps(sm.report, indent=2))

    # upcoming fixtures: everything kicking off in the next 9 days (about two rounds)
    kt = pd.to_datetime(fixtures.kickoff_time, utc=True, format="mixed")
    now = pd.Timestamp.now("UTC")
    upcoming = fixtures[(kt >= now - pd.Timedelta(hours=3)) & (kt <= now + pd.Timedelta(days=9))]
    if upcoming.empty and (kt >= now).any():
        # winter or international break: take the 9 days from the next fixture instead
        start = kt[kt >= now].min()
        upcoming = fixtures[(kt >= start) & (kt <= start + pd.Timedelta(days=9))]
    gws = sorted(upcoming.gameweek.unique())
    rows = []
    for fx in upcoming.itertuples():
        Ff = fixture_features(fx.home_key, fx.away_key, states)
        h, a = sm.predict_fixture(Ff)
        r = {"match_key": fx.match_key, "gameweek": fx.gameweek, "kickoff_time": fx.kickoff_time,
             "home_key": fx.home_key, "away_key": fx.away_key, "home_name": fx.home_name, "away_name": fx.away_name}
        for side, d in (("home", h), ("away", a)):
            for t in COUNT_TARGETS + (["possession", "passes"] if RICH else []):
                r[f"{side}_{t}"] = round(d[t], 2)
            if RICH:
                r[f"{side}_passes_curve_a"], r[f"{side}_passes_curve_b"] = d["passes_curve"]["a"], d["passes_curve"]["b"]
        r.update(markets(h, a, sm.alpha))
        blend, extra = match_block(mm, Ff, h, a)
        r.update({k: round(v, 4) for k, v in blend.items()})
        for m, v in extra["models"].items():
            for name, x in zip(("home_win", "draw", "away_win", "over_2.5", "btts", "xg_home", "xg_away"), v):
                r[f"m_{m}_{name}"] = x
        r["top_scores"] = json.dumps(extra["top_scores"])
        r["score_grid"] = json.dumps(extra["grid"])
        rows.append(r)
    pd.DataFrame(rows).to_csv(OUT / "predictions.csv", index=False)

    # matchup matrix for the screener: every current club at home vs every other
    cur = teams[teams.in_current_season].team_key.tolist()
    matrix = {}
    for hk in cur:
        for ak in cur:
            if hk == ak:
                continue
            Ff = fixture_features(hk, ak, states)
            h, a = sm.predict_fixture(Ff)
            mk = markets(h, a, sm.alpha)
            blend, extra = match_block(mm, Ff, h, a)
            mk.update(blend)
            matrix[f"{hk}|{ak}"] = {
                "home": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in h.items() if k not in ("team",)},
                "away": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items() if k not in ("team",)},
                "p": {k: round(mk[k], 4) for k in ("p_home_win", "p_draw", "p_away_win", "p_btts",
                                         "p_total_goals_over_2.5", "p_total_corners_over_9.5",
                                         "p_total_cards_over_3.5")},
                **extra,
            }
    (OUT / "matchup_matrix.json").write_text(json.dumps(matrix))
    elo = {k: round(s.elo, 1) for k, s in states.items()}
    (OUT / "elo.json").write_text(json.dumps(elo, indent=1))
    print(json.dumps(sm.report, indent=1))
    print(f"predictions for GW {gws}: {len(rows)} fixtures")


if __name__ == "__main__":
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else "epl")
