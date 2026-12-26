"""Service worker and page script shared by the football, EuroLeague and NBA phone apps.

The page and its data are network-first, so opening the app online always shows the
latest build; the saved copy is only for offline use or a connection that hangs.
(The first versions served the page from the cache first, which kept showing old
builds. Their caches are named "shell-"; finding one reloads the open page once.)
"""

SW = """// Service worker: page and data network-first, saved copy for offline use.
const VERSION = "__VERSION__", P = "__PREFIX__", CACHE = P + "page-" + VERSION, DATA = P + "data";
const SHELL = ["./", "index.html", "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png"];
const FRESH = { cache: "no-cache" };   // ask the server even if the browser holds a recent copy
self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL.map(u => new Request(u, { cache: "reload" })))).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil((async () => {
    const keys = await caches.keys(), old = keys.filter(k => k.startsWith(P + "shell-"));
    await Promise.all(keys.filter(k => k.startsWith(P + "page-") && k !== CACHE).concat(old).map(k => caches.delete(k)));
    await self.clients.claim();
    // Coming from a cache-first version: the open page is an old build, so reload it. Not awaited: the reload waits for this worker.
    if (old.length) (await self.clients.matchAll({ type: "window" })).forEach(c => c.navigate(c.url).catch(() => {}));
  })());
});
const saved = req => caches.open(CACHE).then(c => c.match(req)).then(r => r || caches.open(DATA).then(c => c.match(req)));
/* newest from the network, else the saved copy; the page itself gives up waiting after 6 seconds if there is a copy */
async function networkFirst(req, name, key, wait) {
  const net = fetch(req.mode === "navigate" ? req.url : req, FRESH).then(r => {
    if (r.ok) { const copy = r.clone(); caches.open(name).then(c => c.put(key, copy)); }
    return r;
  });
  const slow = wait ? new Promise(ok => setTimeout(() => saved(key).then(r => r && ok(r)), wait)) : new Promise(() => {});
  try { return await Promise.race([net, slow]); }
  catch (err) { const r = await saved(key); if (r) return r; throw err; }
}
self.addEventListener("fetch", e => {
  const req = e.request, url = new URL(req.url), root = new URL("./", location.href).pathname;
  if (req.method !== "GET") return;
  if (url.origin === location.origin) {
    if (!url.pathname.startsWith(root)) return;
    const path = url.pathname.slice(root.length);
    if (req.mode === "navigate") { if (path === "" || path === "index.html") e.respondWith(networkFirst(req, CACHE, "./", 6000)); return; }
    if (path.startsWith("data/")) { e.respondWith(networkFirst(req, DATA, req)); return; }
    if (!path.startsWith("icons/") && path !== "manifest.webmanifest") return;   // other apps under this address have their own worker
  } else if (!/(gstatic|googleapis)\\.com$/.test(url.hostname)) return;
  // icons and fonts rarely change: saved copy first
  e.respondWith(saved(req).then(hit => hit || fetch(req).then(r => {
    if (r.ok) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(req, copy)); }
    return r;
  })));
});
"""

TAIL = """
<script>
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).catch(() => {}));
}
/* A phone usually resumes the app where it was left instead of opening it again. So on coming back,
   compare the published worker with the version this page was built with, and reload if there is a newer one. */
const BUILD = "__VERSION__";
let checkedAt = Date.now(), checking = false;
async function checkForUpdate() {
  if (document.visibilityState !== "visible" || checking || Date.now() - checkedAt < 60e3) return;
  checking = true;
  try {
    const r = await fetch("sw.js", { cache: "no-store" }), m = r.ok && (await r.text()).match(/VERSION = "([^"]+)"/);
    checkedAt = Date.now();
    if (m && m[1] !== BUILD) location.reload();
  } catch (e) { /* offline: try again next time */ }
  checking = false;
}
document.addEventListener("visibilitychange", checkForUpdate);
window.addEventListener("pageshow", checkForUpdate);
window.addEventListener("focus", checkForUpdate);
</script>
</body>
</html>
"""


def page_tail(version: str) -> str:
    """End of the page. version must be the one given to service_worker."""
    return TAIL.replace("__VERSION__", version)


def service_worker(version: str, prefix: str = "") -> str:
    """prefix keeps the caches of apps on the same site apart, e.g. "nba-"."""
    return SW.replace("__VERSION__", version).replace("__PREFIX__", prefix)
