"""Compare model probabilities with bookmaker prices and list value bets.

Input: odds in the odds-api.io event format used by the arbitrage tool
(/mnt/project-files/arbitrage, `python -m arb scan --save-raw DIR` or its
sample/odds_sample.json): a JSON list of events, each with home, away, date and
bookmakers -> [{name, updatedAt, odds: [...]}].

For every outcome it takes the best price across bookmakers and computes
expected value per unit staked: EV = P(win) * price + P(push) * 1 - 1.
A positive EV means the price is longer than the model thinks it should be.

Usage:
  python3 src/value_bets.py ODDS.json [--league laliga] [--min-edge 3] [--sample]
Writes output/value_bets.csv and output/value_bets.json (read by the screener).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import nb_pmf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
PROC = ROOT / "data" / "processed"

STAT_FOR_MARKET = {
    "Totals": "goals", "Team Total Home": "goals", "Team Total Away": "goals",
    "Corners": "corners", "Alternative Corners": "corners", "Corners Totals": "corners",
    "Bookings Totals": "cards", "Totals Cards": "cards", "Cards Totals": "cards",
}


def alias_map() -> dict[str, str]:
    t = pd.read_csv(PROC / "teams.csv")
    m = {}
    for row in t.itertuples():
        for a in [row.team_key, row.name, *str(row.aliases).split("|")]:
            m[norm(a)] = row.team_key
    return m


def norm(s: str) -> str:
    return "".join(ch for ch in str(s).lower().replace("&", "and") if ch.isalnum())


def price(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if 1.0 < f <= 50 else None


def line_probs(pmf: np.ndarray, line: float) -> tuple[float, float, float]:
    """P(over), P(exactly line), P(under) for a count with this pmf."""
    k = np.arange(len(pmf))
    return float(pmf[k > line].sum()), float(pmf[k == line].sum()), float(pmf[k < line].sum())


class FixtureDist:
    def __init__(self, row: pd.Series, alpha: dict):
        self.row = row
        self.pmf = {}
        for stat in ("goals", "corners", "cards"):
            a = 0.0 if stat == "goals" else alpha.get(stat, 0.0)
            h, w = nb_pmf(row[f"home_{stat}"], a, 40), nb_pmf(row[f"away_{stat}"], a, 40)
            self.pmf[stat] = {"home": h, "away": w, "total": np.convolve(h, w)}
        gh, ga = self.pmf["goals"]["home"][:16], self.pmf["goals"]["away"][:16]
        self.joint = np.outer(gh, ga) / np.outer(gh, ga).sum()
        grid = row.get("score_grid")
        if isinstance(grid, str) and grid.startswith("["):
            # blended score matrix from the match models (Dixon-Coles corrected): use it for every goal market
            g = np.array(json.loads(grid), dtype=float)
            g /= g.sum()
            self.joint = np.zeros((16, 16))
            self.joint[:g.shape[0], :g.shape[1]] = g
            gh, ga = self.joint.sum(1), self.joint.sum(0)
            tot = np.bincount(np.add.outer(np.arange(16), np.arange(16)).ravel(), weights=self.joint.ravel())
            self.pmf["goals"] = {"home": gh, "away": ga, "total": tot}
        diff = np.subtract.outer(np.arange(16), np.arange(16))
        self.diff_p = {d: float(self.joint[diff == d].sum()) for d in range(-15, 16)}

    def outcomes(self, market: str, entry: dict) -> list[tuple[str, float, float]]:
        """[(outcome, P(win), P(push))] for one market entry."""
        P = lambda cond: sum(p for d, p in self.diff_p.items() if cond(d))
        if market == "ML":
            return [("home", P(lambda d: d > 0), 0), ("draw", P(lambda d: d == 0), 0), ("away", P(lambda d: d < 0), 0)]
        if market == "Both Teams To Score":
            g = self.pmf["goals"]
            yes = float(self.joint[1:, 1:].sum())
            return [("yes", yes, 0), ("no", 1 - yes, 0)]
        if market == "Draw No Bet":
            dr = P(lambda d: d == 0)
            return [("home", P(lambda d: d > 0), dr), ("away", P(lambda d: d < 0), dr)]
        if market == "Spread":
            hdp = float(entry["hdp"])
            if abs(hdp * 4) % 2 == 1:
                return []  # quarter lines settle half/half; skipped
            return [("home", P(lambda d: d + hdp > 0), P(lambda d: d + hdp == 0)),
                    ("away", P(lambda d: d + hdp < 0), P(lambda d: d + hdp == 0))]
        stat = STAT_FOR_MARKET.get(market)
        if not stat:
            return []
        line = float(entry["hdp"])
        if abs(line * 4) % 2 == 1 or (stat == "cards" and line > 12):
            return []  # quarter lines, or booking-points lines (10 per yellow) the model does not cover
        side = "home" if market.endswith("Home") else "away" if market.endswith("Away") else "total"
        over, exact, under = line_probs(self.pmf[stat][side], line)
        if price(entry.get("exactly")):
            return [("over", over, 0), ("exactly", exact, 0), ("under", under, 0)]
        return [("over", over, exact), ("under", under, exact)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("odds")
    ap.add_argument("--min-edge", type=float, default=3.0, help="minimum EV in % to list")
    ap.add_argument("--sample", action="store_true", help="mark output as made-up sample odds")
    ap.add_argument("--league", default="epl", help="epl, laliga, bundesliga, seriea or ligue1")
    args = ap.parse_args()
    global OUT, PROC
    if args.league != "epl":
        OUT, PROC = OUT / args.league, PROC / args.league

    events = json.loads(Path(args.odds).read_text())
    if isinstance(events, dict):
        events = events.get("events") or events.get("data") or [events]
    try:
        preds = pd.read_csv(OUT / "predictions.csv")
    except pd.errors.EmptyDataError:  # no fixtures in the next 9 days
        preds = pd.DataFrame(columns=["home_key", "away_key"])
    report = json.loads((OUT / "model_report.json").read_text())
    alpha = {k: v.get("nb_alpha", 0.0) for k, v in report.items()}
    aliases = alias_map()
    matrix = json.loads((OUT / "matchup_matrix.json").read_text())
    names = dict(pd.read_csv(PROC / "teams.csv")[["team_key", "name"]].values)

    rows, unmatched = [], []
    for ev in events:
        hk, ak = aliases.get(norm(ev.get("home"))), aliases.get(norm(ev.get("away")))
        cand = preds[(preds.home_key == hk) & (preds.away_key == ak)]
        if not cand.empty:
            fx = cand.iloc[0]
        elif f"{hk}|{ak}" in matrix:  # not in the next two gameweeks: use the current matchup estimate
            mm = matrix[f"{hk}|{ak}"]
            fx = pd.Series({"match_key": f"{str(ev.get('date', ''))[:10]}_{hk}_{ak}", "kickoff_time": ev.get("date"),
                            "home_name": names[hk], "away_name": names[ak],
                            **{f"{side}_{s}": mm[side][s] for side in ("home", "away") for s in ("goals", "corners", "cards")},
                            "score_grid": json.dumps(mm["grid"]) if "grid" in mm else None})
        else:
            unmatched.append(f"{ev.get('home')} v {ev.get('away')}")
            continue
        dist = FixtureDist(fx, alpha)
        best: dict[tuple, dict] = {}
        for book, markets in (ev.get("bookmakers") or {}).items():
            for m in markets or []:
                for entry in m.get("odds") or []:
                    three_way = bool(price(entry.get("exactly")))
                    for outcome, p_win, p_push in dist.outcomes(m.get("name", ""), entry):
                        pr = price(entry.get(outcome))
                        if not pr:
                            continue
                        key = (m["name"], entry.get("hdp"), three_way, outcome)
                        if key not in best or pr > best[key]["price"]:
                            best[key] = {"price": pr, "book": book, "p": p_win, "push": p_push}
        for (market, line, three_way, outcome), b in best.items():
            ev_pct = (b["p"] * b["price"] + b["push"] - 1) * 100
            fair = (1 - b["push"]) / b["p"] if b["p"] > 0 else math.inf
            kelly = max(0.0, ((b["price"] - 1) * b["p"] - (1 - b["p"] - b["push"])) / (b["price"] - 1)) if b["price"] > 1 else 0
            rows.append({
                "match_key": fx.match_key, "kickoff_time": fx.kickoff_time, "home": fx.home_name, "away": fx.away_name,
                "market": market + (" (3-way)" if three_way else ""), "line": line, "outcome": outcome,
                "best_price": b["price"], "bookmaker": b["book"], "model_prob": round(b["p"], 4),
                "push_prob": round(b["push"], 4), "fair_price": round(fair, 2), "ev_pct": round(ev_pct, 2),
                "quarter_kelly_pct": round(kelly * 25, 2),
            })
    df = pd.DataFrame(rows).sort_values("ev_pct", ascending=False) if rows else pd.DataFrame()
    value = df[df.ev_pct >= args.min_edge] if not df.empty else df
    value.to_csv(OUT / "value_bets.csv", index=False)
    payload = {"generated": pd.Timestamp.now("UTC").strftime("%Y-%m-%d %H:%M UTC"), "sample": args.sample,
               "min_edge": args.min_edge, "source": Path(args.odds).name,
               "rows": json.loads(value.to_json(orient="records")) if not value.empty else []}
    (OUT / "value_bets.json").write_text(json.dumps(payload))
    print(f"{len(df)} priced outcomes, {len(value)} with EV >= {args.min_edge}%")
    if unmatched:
        print("not matched to a predicted fixture:", ", ".join(unmatched))
    if not value.empty:
        print(value.head(15)[["home", "away", "market", "line", "outcome", "best_price", "bookmaker", "fair_price", "ev_pct"]].to_string(index=False))


if __name__ == "__main__":
    main()
