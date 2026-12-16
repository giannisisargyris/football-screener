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
from pathlib import Path

from league import BASE, L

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

TAIL = """
<script>
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
}
</script>
</body>
</html>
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

SW = """// Service worker: app shell cache-first, game data network-first with offline fallback.
const VERSION = "__VERSION__", P = "__PREFIX__-";
const SHELL = ["./", "index.html", "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png"];
self.addEventListener("install", e => {
  e.waitUntil(caches.open(P + "shell-" + VERSION).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith(P + "shell-") && k !== P + "shell-" + VERSION).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (url.origin === location.origin && url.pathname.includes("/__KEY__/data/")) {
    e.respondWith(fetch(e.request).then(r => { const copy = r.clone(); caches.open(P + "data").then(c => c.put(e.request, copy)); return r; })
      .catch(() => caches.match(e.request)));
    return;
  }
  e.respondWith(caches.match(e.request).then(hit => hit || fetch(e.request).then(r => {
    if (r.ok && (url.origin === location.origin || url.hostname.endsWith("gstatic.com") || url.hostname.endsWith("googleapis.com"))) {
      const copy = r.clone(); caches.open(P + "shell-" + VERSION).then(c => c.put(e.request, copy));
    }
    return r;
  })));
});
"""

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
    (APP / "index.html").write_text(head.replace("__PAGE_HEAD__", page_head) + page[cut:] + TAIL)
    (APP / "manifest.webmanifest").write_text(json.dumps(MANIFEST, indent=2))
    data = ROOT / "output" / "screener_data.json"
    (APP / "data").mkdir(exist_ok=True)
    shutil.copy(data, APP / "data" / f"{L.key}.json")
    version = str(int(data.stat().st_mtime))
    (APP / "sw.js").write_text(SW.replace("__VERSION__", version).replace("__KEY__", L.key).replace("__PREFIX__", "el" if L.key == "euroleague" else L.key))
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
