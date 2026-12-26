# Football team profiles, stat predictions and screener

> **Basketball (EuroLeague and NBA)** lives in [`basketball/`](basketball/README.md): same screener and
> phone app, published at `<pages-url>/euroleague/` and `<pages-url>/nba/` by the same workflow.

Six leagues: Premier League, Championship, La Liga, Bundesliga, Serie A and Ligue 1, plus the three UEFA
club competitions (Champions League, Europa League, Conference League), with a switcher in the screener.

| League | Source | Stats |
|---|---|---|
| Premier League | [FPL Core Insights](https://github.com/olbauday/FPL-Core-Insights) + open-matchday for goal times and corners by half | Full: xG, possession, passes, tackles, pressing and everything below |
| Champions League, Europa League, Conference League | [open-matchday](https://github.com/oladeeayo/open-matchday) for the European matches and 35 domestic first divisions (2026/27) | Goals and goal minutes only |
| Championship, La Liga, Bundesliga, Serie A, Ligue 1 | [open-matchday](https://github.com/oladeeayo/open-matchday) for 2026/27 (daily, 00:00 UTC) + [Club-Football-Match-Data](https://github.com/xgabora/Club-Football-Match-Data) (football-data.co.uk) for 2024/25 and 2025/26 | Goals, shots, shots on target, fouls, corners, cards, half-time scores, goal minutes, corners by half (not for the Championship: too few matches have them) |

open-matchday is free for non-commercial use with attribution; the screener footer links every source.
For the five other leagues the screener drops xG, possession, passes, tackles,
PPDA, field tilt and expected points, and the models predict goals, shots, shots on
target, corners, fouls and cards.

Season 2026/27 team profiles, per-match stat predictions and an interactive screener.
Data comes from [FPL Core Insights](https://github.com/olbauday/FPL-Core-Insights),
an open dataset of Premier League team match stats that refreshes twice a day
(07:30 and 17:30 UTC). Its author asks for a link back when the data is reused,
which the screener footer includes.

## Run it

```bash
pip install -r requirements.txt
./run_all.sh                                   # fetch, build, train, profile (~1 minute)
python3 -m http.server -d screener 8000        # open http://localhost:8000
python3 src/model.py laliga                    # one league: epl, championship, laliga, bundesliga, seriea, ligue1
```

## Phone app

`app/` is the screener as an installable web app (built by `src/build_app.py`): it gets
a home-screen icon, opens full screen without browser bars, and keeps the last data
for offline use (opening or returning to it online loads the newest version: `src/pwa.py`).

Hosting on GitHub Pages (free, refreshes itself twice a day):
1. Create a public GitHub repository and push this folder to its `main` branch.
2. In the repository, open Settings > Pages and set Source to "GitHub Actions".
3. The workflow in `.github/workflows/refresh.yml` runs on that push, then at 08:15 and
   18:15 UTC every day. The app is at `https://<user>.github.io/<repo>/`.

Install on a phone:
- **iPhone:** open the link in Safari, tap Share, then "Add to Home Screen".
- **Android:** open the link in Chrome, tap the menu (three dots), then "Install app"
  (or "Add to Home screen").

## What each step does

| Script | Output | Notes |
|---|---|---|
| `src/fetch_data.py` | `data/raw/<season>/` | 2024/25, 2025/26 and 2026/27 league matches plus upcoming fixtures |
| `src/build_dataset.py` | `data/processed/teams.csv`, `matches.csv`, `team_matches.csv`, `fixtures.csv` | Clean tables, one row per team per match in `team_matches.csv` |
| `src/model.py` | `output/model_report.json`, `predictions.csv`, `matchup_matrix.json`, `elo.json` | Trains and evaluates the models, predicts the next two gameweeks |
| `src/profiles.py` | `output/team_profiles.csv`, `screener_data.json` | Season profiles, home/away and opponent-tier splits, head-to-head records |
| `src/correlations.py` | `correlations` in `screener_data.json` | Called by `profiles.py` (see Correlations) |
| `src/value_bets.py ODDS.json` | `output/value_bets.csv`, `value_bets.json` | Optional: model vs bookmaker prices (see below) |
| `src/build_europe.py` | `data/processed/europe/all_matches.csv`, `data/processed/<ucl/uel/uecl>/…` | European matches, fixtures, each club's domestic record (team names mapped in `src/europe.py`) |
| `src/model_europe.py` | `output/<ucl/uel/uecl>/…` | Cross-league strength model, walk-forward back-test, predictions and matchup matrix |
| `src/build_league.py` | `data/processed/<league>/…`, `data/processed/epl_timing.csv` | Same tables for the other five leagues (team names mapped in `src/leagues.py`) |
| `src/model_players.py` | `output/player_model_report.json`, adds to `screener/data/<league>_players.json` | Chances and minimum odds for each player's next match, with a back-test (see Next-match player chances) |
| `src/build_players.py` | `output/<league>/player_matches.csv`, `screener/data/<league>_players.json` | Per-match player stats for all nine competitions (see Player stats) |
| `screener/index.html` | | Static page reading `screener/data/<league>.json` |
| `src/build_app.py` | `app/` | Installable phone app: page + manifest + icons + offline service worker + data |

Other leagues write to `output/<league>/`; the Premier League stays in `output/`.

## KPIs (Team and KPIs tabs, `output/team_kpis.csv`)

- **Attack:** xG per match, goals minus xG, xG per shot, shot conversion, shots on target %, big chances and big-chance conversion.
- **Defence:** xG against, goals minus xG against, keeper goals prevented (xG on target faced minus goals), clean sheet %.
- **Pressing:** PPDA (approximate: opponent own-half passes per tackle won, interception or foul, since the data has no pitch zones), ball recoveries, field tilt.
- **Control:** possession, pass accuracy, final-third passes, chances created.
- **Luck and schedule:** expected points from xG, points minus xPts, opponent-adjusted xG difference, average Elo of opponents played and of the next five.
- **Discipline:** fouls, cards, fouls won.
- **Form:** rolling 5 and 10-match xG for/against and points, Elo history, and a hot/cold trend (last-5 xG difference vs season).
- **Hit rates:** win, over 1.5/2.5/3.5 goals, both teams score, team scores, clean sheet, 10+ corners, team 5+ corners, 4+ cards, team 2+ cards, for all/home/away/last 10.

- **Timing (all leagues):** goals and corners per match in each half (for and against), and goals per 15-minute period in a team's matches.

Not possible with this data: referee profiles (no referee names), leading/level/trailing
splits (goal minutes don't say which team scored, except in the Bundesliga), and high
turnovers (no pitch locations).
Recoveries, final-third passes, chances created and fouls won are summed from player
match stats, so they cover this season only.

## Correlations

The Correlations tab shows how match stats move together, for each of the six domestic leagues, over every match since
2024/25: a team's own stats against each other, a team's stats against its opponent's, and match totals. "Adjusted for
clubs" removes each club's season level, the opponent's season level and home advantage, leaving what changes from match
to match. Links whose 99% range (600 resamples of whole matches) includes zero are shown as unclear.

- Possession, passes, tackles and xG are Premier League only. The other five leagues have goals, shots, shots on target,
  corners, fouls and yellow cards. The European cups have goals only, so no matrix.
- Tackles use 2025/26 onward, because the 2024/25 feed counts only tackles won.
- These are links inside the same match, not causes and not predictions.

## Player stats

`src/build_players.py` reads open-matchday's `players_2627.csv` for every league and European competition:
minutes, starts, goals, assists, shots, shots on target, fouls committed and won, cards and keeper saves, one row
per player per match, this season only. The Premier League also gets xG, xA, tackles (won and lost) and chances
created from FPL Core Insights; the two sources are paired by match, minutes and name. The Players tab has
averages, prop hit rates for any line, and a page per player; Team and Matchup show the clubs' players.

- **Minutes are repaired.** For starters who scored, assisted or were booked and later went off, the feed gives the
  minute of that event instead of when they left, and it gives sent-off players 90. `fix_minutes` works the real
  minutes out from when the substitutes came on. Against FPL Core Insights, 97% of the repaired feed is within
  two minutes; what can't be worked out is left empty and kept out of per-90 rates. The Premier League uses
  FPL minutes directly.
- Hit rates are past results, not predictions (see Next-match player chances below). There is no injury or suspension data.
- A league whose player file is missing or broken only loses its player stats; the rest of the app still builds.

### Next-match player chances

`src/model_players.py` estimates each player's chance of going over a line in his club's next match, **if he starts**.
It pools all nine competitions: the player's rate per 90 averaged with his position's, his usual minutes when starting,
what the opponent gives up, home advantage and the Elo gap go into a Poisson regression, and a negative-binomial spread
turns the expected count into a chance for any line. The app shows the minimum odds that leave a 3% edge.

Back-test: starters from 1 November 2026 on, refitted weekly on earlier matches, settings chosen on October only.
The baseline is the player's hit rate in earlier starts averaged with his position's. Results are rewritten on every
run to `output/player_model_report.json` and the Model tab. At 26 December 2026 (log-loss, 95% range from resampling matches):

| Stat | Starts | Improvement | 95% range |
|---|---|---|---|
| Shots | 12,020 | +3.0% | +2.4% to +3.5% |
| Shots on target | 12,020 | +2.5% | +1.9% to +3.0% |
| Goals | 12,020 | +1.7% | +1.0% to +2.4% |
| Assists | 12,020 | +1.0% | +0.4% to +1.6% |
| Goals + assists | 12,020 | +1.6% | +0.8% to +2.3% |
| Fouls committed | 12,020 | +1.0% | +0.8% to +1.3% |
| Fouls won | 12,020 | +1.9% | +1.7% to +2.2% |
| Cards | 12,020 | +0.0% | -0.3% to +0.3% |
| Tackles (Premier League) | 1,432 | +1.4% | +0.7% to +2.2% |
| Chances created (Premier League) | 1,432 | +3.5% | +2.0% to +5.0% |
| Keeper saves | 1,202 | +5.5% | +3.7% to +7.2% |

This says the chances are better than hit rates, not that they beat bookmakers: there are no past player odds to test
against. The curve that keeps top shooters from being underrated was added after a look at the test period, but the stats
that use it were picked on October. Not modelled: team news, injuries, suspensions, referees, and set-piece or penalty duty.

## Models

Features are built only from matches before kickoff: each team's exponentially
weighted averages (about a 6.5-match half-life) of what it produced and conceded
for 12 stats, the opponent's same averages, home advantage, and a results-based
Elo rating carried across seasons.

- **Goals, corners, fouls, tackles won, yellow cards, cards, shots on target:**
  Poisson GLM, Poisson gradient boosting or the average of both, whichever had the
  lowest Poisson deviance on a 2025/26 hold-out (the blend won for every stat). A negative binomial spread fitted to hold-out errors turns
  expected values into over/under probabilities.
- **Possession:** ridge regression, normalised so both teams add up to 100.
- **Total passes:** Poisson GLM that takes possession as an input, so
  `passes = exp(a + b * possession)` per team per fixture (`*_passes_curve_a/b`
  in `predictions.csv`).
- **Result, BTTS, total goals and every other goal market:** a blend of four match
  models (`src/match_models.py`), each giving a full score matrix with the Dixon-Coles
  low-score correction:
  - *Stats model*: expected goals from the goals model above.
  - *Dixon-Coles*: attack and defence strength per club plus home advantage, fitted on
    goals by weighted Poisson likelihood (240-day half-life, light shrinkage for promoted clubs).
  - *xG model* (Premier League): the same strength model fitted on xG. Other leagues fit it on
    shots on target times the league's goals per shot on target (*Shots model*).
  - *Elo*: expected goals from the pre-match Elo gap (Poisson regression).
  - *Blend*: weighted average of the four score matrices. Weights minimise 1X2 + over 2.5
    log-loss on the second half of 2025/26 (walk-forward), then are shrunk halfway to equal.

  All markets come from the blended matrix, so they agree with each other: 1X2, double
  chance, draw no bet, handicap ±1.5/2.5, total goals 0.5 to 5.5, team goals, BTTS,
  BTTS and over 2.5, clean sheet, win to nil, exact total goals and correct score
  (`top_scores` and an 8x8 `score_grid` in `predictions.csv`; `m_<model>_*` columns hold
  each model's own 1X2, over 2.5, BTTS and expected goals). `value_bets.py` prices goal
  markets from the same grid.

  Back-test (`match_models` in `model_report.json`, Model tab): walk forward one week at a
  time over the current season, refitting before each week. In the Championship the blend only just beats base rates on 1X2
  (log-loss 1.072 against 1.076 over 264 matches, and no better on over 2.5 or BTTS);
  which single model is best changes by league, and the blend is never far from the best,
  which is why it's the default.

Accuracy on the 2026/27 matches so far (trained on earlier seasons only, average
miss per team per match) is in `output/model_report.json` and on the screener's
Model tab. The models beat a team-average baseline on every stat. Win/draw/loss
probabilities score a log-loss of 1.018 vs 1.073 from base rates alone.

## European competitions

The free feed has only scores and goal minutes for European matches, and a club plays five
to eight of them before the knockouts. So `src/model_europe.py` fits one Poisson strength
model on every 2026/27 match from the European clubs' domestic leagues (about 4,000) plus
the European matches. Club attack and defence are shrunk toward their league; each league's
strength is shrunk toward a prior from its country's (approximate) UEFA coefficient, and the
European results set how much the prior counts and correct each league. A "Europe only" model
on European matches alone is the yardstick, and the blend weights come from a walk-forward
back-test (refit before each European week). On the 252 league-phase matches so far the blend
scores a 1X2 log-loss of 0.939 against 1.035 from base rates. The shrinkage settings were tuned
on that same back-test, so it's slightly flattering.

Clubs from leagues open-matchday doesn't carry (Azerbaijan, Armenia, Serbia, Albania, Bosnia,
Georgia, Andorra, Lithuania, Gibraltar, Latvia) are rated from European results and the
coefficient alone. New clubs (knockout play-offs, next season) must be added to `TEAMS` in
`src/europe.py`; `build_europe.py` stops and names them. Corners, cards and shots markets are
not available for the European tabs.

## Joining with bookmaker odds

- `data/processed/teams.csv` has a stable `team_key` (for example `manchester-united`)
  and an `aliases` column (pipe-separated: `Manchester United|Man Utd|Man United|...`)
  for mapping bookmaker team names.
- Every match and fixture has `match_key = <YYYY-MM-DD UTC>_<home team_key>_<away team_key>`,
  for example `2026-11-29_arsenal_manchester-city`.
- `output/predictions.csv` has model probabilities for common markets: 1X2, BTTS,
  team and match totals over/under for goals, corners, cards, fouls, tackles and
  shots on target (columns `p_total_corners_over_9.5`, `p_home_cards_over_1.5`, and so on).

## Value bets

`python3 src/value_bets.py odds.json` reads odds in the odds-api.io format the
arbitrage tool uses (`/mnt/project-files/arbitrage`, `--save-raw` output). It maps
bookmaker team names through `teams.csv` aliases, takes the best price per outcome,
and computes edge = P(win) x odds + P(refund) - 1. Then rerun `src/profiles.py` and
copy `output/screener_data.json` to `screener/` to show them on the Value bets tab.
Markets: 1X2, BTTS, Draw No Bet, goal handicap (Spread), total and team goals,
corners (2-way and 3-way), cards. Quarter lines and booking-point lines are skipped.
Without odds, the tab has a manual checker: type a price, see the edge.

## Limits

- Single-match stats are noisy, so per-match errors stay large even when the
  model beats the baselines. Over many matches the edge is what counts.
- Promoted clubs (Coventry, Hull, Ipswich) have only this season's matches, so
  their estimates move more from week to week.
- Head-to-head records go back to 2024/25, so most pairs have two to five meetings.
