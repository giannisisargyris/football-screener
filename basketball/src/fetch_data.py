"""Fetch EuroLeague schedules, results and team box scores.

Primary source: the official EuroLeague API (no key, used by euroleague.net itself)
  - schedule:  https://api-live.euroleague.net/v2/competitions/E/seasons/<E2026>/games
               (fallback https://api-live.euroleague.net/v1/schedules?seasonCode=<E2026>, XML)
  - per game:  https://live.euroleague.net/api/Header?gamecode=N&seasoncode=E2026
               https://live.euroleague.net/api/Boxscore?gamecode=N&seasoncode=E2026
Box scores of finished games never change, so they are cached in data/raw/<season>/games/
and only new games are fetched (the GitHub workflow keeps that folder between runs).

Fallback for results only: if the official API can't be reached, finished games come from
the public SQLite file of github.com/umutseve4/euroleague-pipeline (built daily from the same
official endpoints, seasons 2025/26 on). Upcoming fixtures need the official schedule.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
SEASONS = ["E2024", "E2025", "E2026"]          # 2024/25, 2025/26, 2026/27 (current)
CURRENT = SEASONS[-1]
API = "https://api-live.euroleague.net"
LIVE = "https://live.euroleague.net/api"
MIRROR = "https://raw.githubusercontent.com/umutseve4/euroleague-pipeline/HEAD/data/euroleague.db"
# The live API answers 403 to library default user agents.
UA = {"User-Agent": "Mozilla/5.0 (compatible; euroleague-screener; +https://github.com/giannisisargyris/football-screener)",
      "Accept": "application/json, text/xml;q=0.9, */*;q=0.5"}


def get(url: str, params: dict | None = None, retries: int = 3, delay: float = 0.25) -> bytes | None:
    if params:
        url += "?" + urllib.parse.urlencode(params)
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                body = r.read()
            time.sleep(delay)
            return body
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        time.sleep(2 ** attempt)
    raise RuntimeError(f"{url}: {last}")


def schedule(season: str) -> list[dict]:
    """Every game of a season (played and upcoming) as plain dicts."""
    out: list[dict] = []
    try:
        body = get(f"{API}/v2/competitions/E/seasons/{season}/games")
        data = json.loads(body or b"{}")
        rows = data.get("data", data if isinstance(data, list) else [])
        for g in rows:
            local, road = g.get("local") or {}, g.get("road") or {}
            out.append({
                "gamecode": int(g.get("gameCode") or g.get("code") or 0),
                "round": int(g.get("round") or 0),
                "phase": ((g.get("phaseType") or {}).get("code") or "").upper(),
                "date": g.get("date") or g.get("utcDate") or "",
                "utc": g.get("utcDate") or "",
                "home": ((local.get("club") or {}).get("code") or "").strip(),
                "away": ((road.get("club") or {}).get("code") or "").strip(),
                "home_name": ((local.get("club") or {}).get("name") or "").strip(),
                "away_name": ((road.get("club") or {}).get("name") or "").strip(),
                "played": bool(g.get("played")),
                "home_pts": local.get("score"), "away_pts": road.get("score"),
            })
        out = [g for g in out if g["gamecode"] and g["home"] and g["away"]]
    except Exception as e:  # noqa: BLE001 - try the XML endpoint next
        print(f"  v2 games for {season} failed: {e}", file=sys.stderr)
    if out:
        return out
    body = get(f"{API}/v1/schedules", {"seasonCode": season})
    root = ET.fromstring(body)
    for it in root.iter("item"):
        f = {c.tag.lower(): (c.text or "").strip() for c in it}
        code = f.get("gamecode", "").split("_")[-1]
        if not code.isdigit():
            continue
        out.append({
            "gamecode": int(code), "round": int(f.get("gameday") or 0), "phase": f.get("round", "").upper(),
            "date": f"{f.get('date', '')} {f.get('startime', '')}".strip(), "utc": "",
            "home": f.get("homecode", ""), "away": f.get("awaycode", ""),
            "home_name": f.get("hometeam", ""), "away_name": f.get("awayteam", ""),
            "played": f.get("played", "").lower() == "true", "home_pts": None, "away_pts": None,
        })
    return out


def fetch_official() -> int:
    total_new = 0
    for season in SEASONS:
        d = RAW / season
        (d / "games").mkdir(parents=True, exist_ok=True)
        games = schedule(season)
        if not games:
            raise RuntimeError(f"empty schedule for {season}")
        (d / "schedule.json").write_text(json.dumps(games, indent=0))
        new = 0
        for g in games:
            f = d / "games" / f"{g['gamecode']}.json"
            if not g["played"] or f.exists():
                continue
            header = json.loads(get(f"{LIVE}/Header", {"gamecode": g["gamecode"], "seasoncode": season}) or b"null")
            box = json.loads(get(f"{LIVE}/Boxscore", {"gamecode": g["gamecode"], "seasoncode": season}) or b"null")
            stats = (box or {}).get("Stats") or []
            if not header or header.get("Live") or len(stats) != 2:
                continue  # not final yet: try again next run
            f.write_text(json.dumps({"header": header, "box": box}))
            new += 1
        played = sum(g["played"] for g in games)
        print(f"{season}: {len(games)} games in schedule, {played} played, {new} new box scores")
        total_new += new
    return total_new


def fetch_mirror() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    body = get(MIRROR, retries=3, delay=0)
    (RAW / "mirror.db").write_bytes(body or b"")
    print(f"mirror.db: {len(body or b'') // 1024} KB (results only, no upcoming fixtures)")


def main() -> None:
    try:
        fetch_official()
        (RAW / "SOURCE").write_text("official")
    except Exception as e:  # noqa: BLE001
        print(f"Official EuroLeague API unavailable ({e}); falling back to the mirror.", file=sys.stderr)
        fetch_mirror()
        (RAW / "SOURCE").write_text("mirror")


if __name__ == "__main__":
    main()
