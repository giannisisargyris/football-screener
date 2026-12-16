"""Build the screener with its data embedded inline, for the Claude artifact viewer
(which refuses fetches of side files): screener/artifact.html (EuroLeague) or
nba/screener/artifact.html (NBA)."""
from league import BASE, L

page = (BASE / "screener" / "index.html").read_text().replace("<title>EuroLeague Screener</title>", f"<title>{L.name} Screener</title>")
txt = (L.root / "output" / "screener_data.json").read_text().replace("</", "<\\/")
cut = page.index("<script>")
out = L.root / "screener" / "artifact.html"
out.parent.mkdir(exist_ok=True)
out.write_text(page[:cut] + f'<script type="application/json" id="data-inline">{txt}</script>\n' + page[cut:])
print(f"{out.relative_to(BASE.parent)}: {out.stat().st_size // 1024} KB")
