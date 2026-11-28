"""Package the screener as an installable web app (PWA) in app/.

The app is the same page as screener/index.html plus what a phone needs to install
it: a manifest, home-screen icons, and a service worker that keeps the last data
for offline use and fetches fresh data when online.

Host the app/ folder on any static host (GitHub Pages: see .github/workflows/refresh.yml).
Icons are drawn once with Playwright; rerunning reuses them.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "screener"
APP = ROOT / "app"

HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#12a150">
<meta name="description" content="Team profiles, KPIs, hit rates and stat predictions for Europe's top five football leagues.">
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
    "name": "Football Screener",
    "short_name": "Screener",
    "description": "Team profiles, KPIs, hit rates and stat predictions for the Premier League, La Liga, Bundesliga, Serie A and Ligue 1.",
    "start_url": "./#table",
    "scope": "./",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#eef4ff",
    "theme_color": "#12a150",
    "icons": [
        {"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
        {"src": "icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}

SW = """// Service worker: app shell cache-first, league data network-first with offline fallback.
const VERSION = "__VERSION__";
const SHELL = ["./", "index.html", "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png"];
self.addEventListener("install", e => {
  e.waitUntil(caches.open("shell-" + VERSION).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith("shell-") && k !== "shell-" + VERSION).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (url.origin === location.origin && url.pathname.includes("/data/")) {
    e.respondWith(fetch(e.request).then(r => { const copy = r.clone(); caches.open("data").then(c => c.put(e.request, copy)); return r; })
      .catch(() => caches.match(e.request)));
    return;
  }
  e.respondWith(caches.match(e.request).then(hit => hit || fetch(e.request).then(r => {
    if (r.ok && (url.origin === location.origin || url.hostname.endsWith("gstatic.com") || url.hostname.endsWith("googleapis.com"))) {
      const copy = r.clone(); caches.open("shell-" + VERSION).then(c => c.put(e.request, copy));
    }
    return r;
  })));
});
"""

ICON_JS = r"""
const { chromium } = require('playwright');
(async () => {
  const [out] = process.argv.slice(2);
  const svg = (pad, round) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
    <rect width="512" height="512" rx="${round}" fill="#12a150"/>
    <g transform="translate(${pad} ${pad}) scale(${(512 - 2 * pad) / 64})">
      <circle cx="32" cy="32" r="29" fill="#ffffff" stroke="#1b1f3b" stroke-width="3"/>
      <polygon points="32,20 43,28 39,41 25,41 21,28" fill="#1b1f3b"/>
      <path d="M32 20V6M43 28l13-5M39 41l8 12M25 41l-8 12M21 28L8 23" stroke="#1b1f3b" stroke-width="3" fill="none"/>
    </g></svg>`;
  const b = await chromium.launch();
  const p = await b.newPage();
  for (const [name, size, pad, round] of [["icon-192", 192, 70, 112], ["icon-512", 512, 70, 112], ["icon-maskable-512", 512, 120, 0], ["apple-touch-icon", 180, 70, 0]]) {
    await p.setViewportSize({ width: size, height: size });
    await p.setContent(`<style>html,body{margin:0;background:transparent}</style><img src="data:image/svg+xml;base64,${Buffer.from(svg(pad, round)).toString('base64')}" width="${size}" height="${size}">`);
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
    (APP / "index.html").write_text(HEAD.replace("__PAGE_HEAD__", page_head) + page[cut:] + TAIL)
    (APP / "manifest.webmanifest").write_text(json.dumps(MANIFEST, indent=2))
    if (APP / "data").exists():
        shutil.rmtree(APP / "data")
    shutil.copytree(SRC / "data", APP / "data")
    stamp = json.loads((SRC / "data" / "epl.json").read_text())["generated"]
    (APP / "sw.js").write_text(SW.replace("__VERSION__", stamp.replace(" ", "-")))
    if not (APP / "icons" / "icon-512.png").exists():
        js = APP / "icons" / "_make_icons.js"
        js.write_text(ICON_JS)
        subprocess.run(["node", str(js), str(APP / "icons")], check=True)
        js.unlink()
    (APP / ".nojekyll").write_text("")
    print(f"app built in {APP} (data from {stamp})")


if __name__ == "__main__":
    main()
