"""Build screener/artifact.html: the screener page with every league's data embedded.

The Claude artifact viewer (notably the phone app) refuses fetches of side files, so the
published artifact carries its data inline. The standalone app in app/ still fetches.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
page = (ROOT / "screener" / "index.html").read_text()
blocks = []
for f in sorted((ROOT / "screener" / "data").glob("*.json")):
    txt = f.read_text().replace("</", "<\\/")
    blocks.append(f'<script type="application/json" id="data-{f.stem}">{txt}</script>')
cut = page.index("<script>")
(ROOT / "screener" / "artifact.html").write_text(page[:cut] + "\n".join(blocks) + "\n" + page[cut:])
print(f"artifact.html: {(ROOT / 'screener' / 'artifact.html').stat().st_size // 1024} KB")
