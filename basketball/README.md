# EuroLeague and NBA team profiles, predictions and screener

> **NBA:** the same code builds an NBA screener at `<pages-url>/nba/` ("NBA" on the home screen).
> See [NBA](#nba) at the end: only fetching and table-building differ; models, profiles and the page are shared.

The basketball sibling of the football screener: same look, same delivery. It is published
with the football app at `https://<user>.github.io/<repo>/euroleague/` and installs on a
phone as its own app ("EuroLeague").

## Data

| Source | What | Notes |
|---|---|---|
| Official EuroLeague API (`api-live.euroleague.net`, `live.euroleague.net`) | Schedule (played and upcoming), final scores, team box scores, points by quarter | No key. Seasons 2024/25, 2025/26 and 2026/27. Finished games are cached in `data/raw/<season>/games/` and never refetched |
| [euroleague-pipeline](https://github.com/umutseve4/euroleague-pipeline) (backup) | Results and box scores from 2025/26, rebuilt daily from the same official feed | Used only when the official API can't be reached. Has no upcoming schedule and no quarters |

Team key = official club code (`OLY`, `PAN`, `MAD`…). `data/processed/teams.csv` has
names and pipe-separated `aliases` for bookmaker names (map in `src/teams.py`; a new club
works without it but gets the API's name). `match_key = <YYYY-MM-DD UTC>_<home>_<away>`.

## Run it

```bash
./run_all.sh            # fetch, build, train, profile, build app + artifact (~1 minute once cached)
python3 -m http.server -d ../app 8000   # then open http://localhost:8000/euroleague/
```

| Script | Output |
|---|---|
| `src/fetch_data.py` | `data/raw/<season>/schedule.json`, `games/<code>.json` (Header + Boxscore) |
| `src/build_dataset.py` | `data/processed/games.csv`, `team_games.csv` (one row per team per game, with the opponent's box score and possessions), `player_games.csv` (one row per player per game), `fixtures.csv`, `teams.csv` |
| `src/model.py` | `output/model_report.json`, `predictions.csv`, `matchup.json` (every home/away pairing), `elo.json`, `backtest.csv` |
| `src/profiles.py` | `output/screener_data.json` |
| `src/build_app.py` | `../app/euroleague/` (page, manifest, icons, offline service worker, data) |
| `src/build_artifact.py` | `screener/artifact.html` (data inline, for the Claude viewer) |

## Players and head to head

- **Players tab:** per-game averages (season, last 5, last season) for everyone on a current roster, sortable and filterable by club. A player page has prop hit rates for any line (points, rebounds, assists, threes, PRA and combos; season, last 10, last 5, home, away), a chart against the line, averages against every club and the game log. The Team tab lists its roster.
- **Matchup tab:** key players for both sides with their scoring against this opponent, and head to head: record, average total and pace, per-game team stats across the meetings, and each meeting's box score (shooting, rebounds, assists, turnovers, quarters when known) with its top four players per side.

## Models

Possessions = FGA + 0.44 × FTA − OREB + TOV (both teams averaged); pace = possessions per 40 minutes.

- **Ratings**: points per 100 possessions = league + offence(team) − defence(opponent) ± home court,
  and pace = league + pace(home) + pace(away), each a weighted ridge regression with a 150-day
  half-life. Expected points = efficiency × expected possessions / 100.
- **Elo**: margin-of-victory Elo (K 22, home +70, a quarter regressed to 1500 between seasons);
  margin = Elo gap × points per Elo point (least squares). Margin only, no total.
- **Stats model**: ridge + gradient boosting on each team's exponentially weighted pre-game
  four factors (eFG%, turnover %, offensive rebound %, free-throw rate), 3-point rate,
  offensive/defensive rating, pace and the Elo gap, predicting each team's points.
- **Blend**: weighted average of margins (all three) and totals (ratings and stats). Weights
  minimise squared error on last season's second half in a weekly walk-forward back-test,
  then are pulled halfway to equal.

Markets: margin and total are normal around the blend, with spreads measured on back-test
errors (about ±11 points for the margin, ±18 for the total). That gives win probability
(no draws), every spread and total line, team points, winning-margin bands and the
overtime chance (density of a regulation tie, scaled to the observed overtime rate).
`predictions.csv` holds `p_home_cover_<line>`, `p_total_over_<line>`, `p_home_over_<line>` and so on.

Back-test on 2026/27 so far (walk-forward, refitted weekly; Model tab): every model beats the
home-court baseline on margin error and win log-loss (blend 0.644 vs 0.704). Totals are
hard to beat: the blend is only slightly better than the recent league average.

## Limits

- Box scores have no player availability: injuries and rest show up only after the fact.
- Early in a season, ratings lean on last season (Elo carry-over, time-weighted regressions).
- Playoff and Final Four games are in the data and the models; their home court is the same parameter.

## NBA

`./run_nba.sh` (about 2 minutes) builds `app/nba/` with the same tabs, models and markets.
Every shared script reads `BB_LEAGUE` (`euroleague` by default, `nba` in `run_nba.sh`); the
differences between leagues are in `src/league.py` (48-minute games, Elo settings, line grids,
"Team" instead of "Club", game score instead of PIR, conferences, no rounds).

| Source | What | Notes |
|---|---|---|
| [sportsdataverse-data](https://github.com/sportsdataverse/sportsdataverse-data) releases (ESPN feed, rebuilt daily) | Schedule with points by quarter, team box scores, player box scores | No key, plain CSV from GitHub. Team data for 2024/25 to 2026/27, players for the last two seasons. Past seasons are cached in `nba/data/raw/` |

| Script | Output (under `nba/`) |
|---|---|
| `src/fetch_nba.py` | `data/raw/nba_schedule_<YYYY>.csv`, `team_box_<YYYY>.csv`, `player_box_<YYYY>.csv` (YYYY = year the season ends) |
| `src/build_dataset_nba.py` | `data/processed/` with the same tables as the EuroLeague; `teams.csv` adds `conf` |
| `model.py`, `profiles.py`, `build_app.py`, `build_artifact.py` | as above, into `nba/output/`, `../app/nba/` and `nba/screener/artifact.html` |

- Team key = the usual abbreviation (`BOS`, `GSW`, `NYK`…); ESPN's codes (`GS`, `NY`, `UTAH`…) are mapped in `src/teams_nba.py`.
  Season code `N2026` = 2026/27. `match_key = <US date>_<home>_<away>`.
- Only the 30 teams' regular season, NBA Cup, play-in and playoff games count (no preseason or All-Star games).
  The Cup final, which doesn't count in the real standings, is in the team records here.
- Standings are ordered by win percentage, with an East/West filter. Fixtures cover the next three weeks.
- Player efficiency is Hollinger's game score (GmSc) in the column the EuroLeague uses for PIR. NBA props add Reb+Ast.
- Neutral-site games (Cup knockouts, international games) still give the listed home team home court.
- Back-test on 2026/27 so far (381 games): blend win log-loss 0.639 vs 0.695 for the home-court baseline,
  margin error 11.5 points vs 12.5; totals 14.8 vs 15.1. Margin spread ±15, total ±19.
