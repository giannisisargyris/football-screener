"""Build screener/artifact.html: the EuroLeague screener with its data embedded inline
(the Claude artifact viewer refuses fetches of side files)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
page = (ROOT / "screener" / "index.html").read_text()
txt = (ROOT / "output" / "screener_data.json").read_text().replace("</", "<\\/")
cut = page.index("<script>")
out = ROOT / "screener" / "artifact.html"
out.write_text(page[:cut] + f'<script type="application/json" id="data-euroleague">{txt}</script>\n' + page[cut:])
print(f"artifact.html: {out.stat().st_size // 1024} KB")
