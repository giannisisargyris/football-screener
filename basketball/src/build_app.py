"""Package a basketball screener as an installable web app in ../app/<league>/ (euroleague or nba).

It is published next to the football app on GitHub Pages, at <pages-url>/<league>/,
with its own manifest, home-screen icons and offline service worker.
Icons are drawn once with Playwright from the league's logo.svg and kept in its icons/ folder (committed);
set REDRAW_ICONS=1 to redraw them after editing the logo.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from league import BASE, L

sys.path.append(str(BASE.parent / "src"))
from pwa import page_tail, service_worker  # noqa: E402

ROOT = L.root
APP = BASE.parent / "app" / L.key
ICONS = L.icons

HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="__THEME__">
<meta name="description" content="__NAME__ team profiles, KPIs, hit rates and game predictions: win probability, spreads and totals.">
<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" href="icons/icon-192.png">
<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="__NAME__">
<style>:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}body{margin:0;font-size:14px}img{max-width:100%}[hidden]{display:none!important}</style>
__PAGE_HEAD__
</head>
<body>
"""

MANIFEST = {
    "name": f"{L.name} Screener",
    "short_name": L.name,
    "description": f"{L.name} team profiles, KPIs, hit rates and game predictions.",
    "id": "./",
    "start_url": "./#table",
    "scope": "./",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#eef4ff",
    "theme_color": L.theme,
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
  const square = logo.replace('rx="15"', 'rx="0"');
  const b = await chromium.launch();
  const p = await b.newPage();
  for (const [name, size, svg] of [["icon-192", 192, logo], ["icon-512", 512, logo], ["icon-maskable-512", 512, square], ["apple-touch-icon", 180, square]]) {
    await p.setViewportSize({ width: size, height: size });
    await p.setContent(`<style>html,body{margin:0;background:transparent}</style><img src="data:image/svg+xml;base64,${Buffer.from(svg).toString('base64')}" width="${size}" height="${size}">`);
    await p.screenshot({ path: `${out}/${name}.png`, omitBackground: true });
  }
  await b.close();
})();
"""


def main() -> None:
    APP.mkdir(parents=True, exist_ok=True)
    page = (BASE / "screener" / "index.html").read_text()
    page = page.replace("<title>EuroLeague Screener</title>", f"<title>{L.name} Screener</title>")
    cut = page.index("</style>") + len("</style>")
    page_head = page[:cut].replace('<meta name="claude:viewport-fit-sides" content="cover">\n', "")
    head = HEAD.replace("__THEME__", L.theme).replace("__NAME__", L.name)
    data = ROOT / "output" / "screener_data.json"
    version = str(int(data.stat().st_mtime))
    (APP / "index.html").write_text(head.replace("__PAGE_HEAD__", page_head) + page[cut:] + page_tail(version))
    (APP / "manifest.webmanifest").write_text(json.dumps(MANIFEST, indent=2))
    (APP / "data").mkdir(exist_ok=True)
    shutil.copy(data, APP / "data" / f"{L.key}.json")
    (APP / "sw.js").write_text(service_worker(version, "el-" if L.key == "euroleague" else f"{L.key}-"))
    if os.environ.get("REDRAW_ICONS") or not (ICONS / "icon-512.png").exists():
        ICONS.mkdir(exist_ok=True)
        js = ROOT / "output" / "_icons.js"
        js.write_text(ICON_JS)
        subprocess.run(["node", str(js), str(ICONS), str(L.logo)], check=True, cwd="/tmp")
        js.unlink()
    shutil.copytree(ICONS, APP / "icons", dirs_exist_ok=True)
    print(f"app/{L.key}: index.html {len((APP / 'index.html').read_text()) // 1024} KB, data {(APP / 'data' / f'{L.key}.json').stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
