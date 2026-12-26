"""Package the screener as an installable web app (PWA) in app/.

The app is the same page as screener/index.html plus what a phone needs to install
it: a manifest, home-screen icons, and a service worker that keeps the last data
for offline use and fetches fresh data when online.

Host the app/ folder on any static host (GitHub Pages: see .github/workflows/refresh.yml).
Icons are drawn once with Playwright; rerunning reuses them.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pwa import page_tail, service_worker  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "screener"
APP = ROOT / "app"

HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#16a34a">
<meta name="description" content="Team profiles, KPIs, hit rates and stat predictions for Europe's top five football leagues, the English Championship and the Champions, Europa and Conference League.">
<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" href="icons/icon-192.png">
<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="Screener">
<style>:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}body{margin:0;font-size:14px}img{max-width:100%}[hidden]{display:none!important}</style>
__PAGE_HEAD__
</head>
<body>
"""

MANIFEST = {
    "name": "Football Screener",
    "short_name": "Screener",
    "description": "Team profiles, KPIs, hit rates and stat predictions for the Premier League, Championship, La Liga, Bundesliga, Serie A, Ligue 1, Champions League, Europa League and Conference League.",
    "start_url": "./#table",
    "scope": "./",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#eef4ff",
    "theme_color": "#16a34a",
    "icons": [
        {"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
        {"src": "icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}

ICON_JS = r"""
const { chromium } = require('playwright'); const fs = require('fs');
(async () => {
  const [out, logoPath] = process.argv.slice(2);
  const logo = fs.readFileSync(logoPath, 'utf8');
  const square = logo.replace('rx="15"', 'rx="0"');          // iOS and maskable icons get rounded by the OS
  const b = await chromium.launch();
  const p = await b.newPage();
  for (const [name, size, svg, inset] of [["icon-192", 192, logo, 0], ["icon-512", 512, logo, 0], ["icon-maskable-512", 512, square, 0], ["apple-touch-icon", 180, square, 0]]) {
    await p.setViewportSize({ width: size, height: size });
    await p.setContent(`<style>html,body{margin:0;background:transparent}</style><img src="data:image/svg+xml;base64,${Buffer.from(svg).toString('base64')}" width="${size}" height="${size}">`);
    await p.screenshot({ path: `${out}/${name}.png`, omitBackground: true });
  }
  await b.close();
})();
"""


def main() -> None:
    APP.mkdir(exist_ok=True)
    (APP / "icons").mkdir(exist_ok=True)
    page = (SRC / "index.html").read_text()
    cut = page.index("</style>") + len("</style>")  # title, fonts and styles go in <head>
    page_head = page[:cut].replace("<title>Premier League Screener</title>", "<title>Football Screener</title>").replace('<meta name="claude:viewport-fit-sides" content="cover">\n', "")
    stamp = json.loads((SRC / "data" / "epl.json").read_text())["generated"]
    version = stamp.replace(" ", "-")
    (APP / "index.html").write_text(HEAD.replace("__PAGE_HEAD__", page_head) + page[cut:] + page_tail(version))
    (APP / "manifest.webmanifest").write_text(json.dumps(MANIFEST, indent=2))
    if (APP / "data").exists():
        shutil.rmtree(APP / "data")
    shutil.copytree(SRC / "data", APP / "data")
    (APP / "sw.js").write_text(service_worker(version))
    logo = ROOT / "src" / "logo.svg"
    icon = APP / "icons" / "icon-512.png"
    # Icons are committed; redraw only when missing or when asked (REDRAW_ICONS=1 after editing src/logo.svg).
    # Don't compare mtimes: a fresh git checkout gives every file the same time.
    if not icon.exists() or os.environ.get("REDRAW_ICONS") == "1":
        js = APP / "icons" / "_make_icons.js"
        js.write_text(ICON_JS)
        subprocess.run(["node", str(js), str(APP / "icons"), str(logo)], check=True)
        js.unlink()
    (APP / ".nojekyll").write_text("")
    print(f"app built in {APP} (data from {stamp})")


if __name__ == "__main__":
    main()
