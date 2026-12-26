#!/usr/bin/env bash
# Refresh data, retrain models, rebuild profiles and the screener data files for all six leagues
# and the three UEFA club competitions.
set -euo pipefail
cd "$(dirname "$0")"
python3 src/fetch_data.py
python3 src/build_dataset.py
python3 src/build_league.py            # Championship, La Liga, Bundesliga, Serie A, Ligue 1 + Premier League goal timing
mkdir -p screener/data
for lg in epl championship laliga bundesliga seriea ligue1; do
  python3 src/model.py "$lg" > /dev/null
  python3 src/profiles.py "$lg"
done
cp output/screener_data.json screener/data/epl.json
for lg in championship laliga bundesliga seriea ligue1; do cp "output/$lg/screener_data.json" "screener/data/$lg.json"; done
# Champions League, Europa League, Conference League: one cross-league strength model for all three
python3 src/build_europe.py
python3 src/model_europe.py > /dev/null
for lg in ucl uel uecl; do
  python3 src/profiles.py "$lg"
  cp "output/$lg/screener_data.json" "screener/data/$lg.json"
done
# Player stats for all nine competitions (warns and carries on if a league has none)
python3 src/build_players.py
# Chances for each player's next match, with a back-test. The app works without them, so a failure only warns.
python3 src/model_players.py || echo "::warning::player predictions not updated"
rm -f screener/screener_data.json
python3 src/build_app.py
python3 src/build_artifact.py
echo "Done. Serve the phone app with: python3 -m http.server -d app 8000  (then open http://localhost:8000)"
