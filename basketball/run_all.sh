#!/usr/bin/env bash
# EuroLeague: fetch games, rebuild tables, retrain models, rebuild profiles and the app.
set -euo pipefail
cd "$(dirname "$0")/src"
python3 fetch_data.py
python3 build_dataset.py
python3 model.py
python3 profiles.py
python3 build_app.py
python3 build_artifact.py
