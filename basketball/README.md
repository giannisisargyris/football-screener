# EuroLeague team profiles, predictions and screener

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
