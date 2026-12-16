#!/usr/bin/env bash
# NBA: fetch games, rebuild tables, retrain models, rebuild profiles and the app (app/nba/).
# Same models, profiles and page as the EuroLeague (run_all.sh); BB_LEAGUE picks the league.
set -euo pipefail
cd "$(dirname "$0")/src"
export BB_LEAGUE=nba
python3 fetch_nba.py
python3 build_dataset_nba.py
python3 model.py
python3 profiles.py
python3 build_app.py
python3 build_artifact.py
