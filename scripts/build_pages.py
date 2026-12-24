"""Build the public Observatory only; never include credentials or local notebooks."""
import json
import runpy
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/swath_observatory"
OUT = ROOT / "dist"


def build():
    OUT.mkdir(exist_ok=True)
    shutil.copytree(SOURCE / "static", OUT / "static", dirs_exist_ok=True)
    shutil.copytree(SOURCE / "data", OUT / "data", dirs_exist_ok=True)
    regions = runpy.run_path(str(SOURCE / "regions.py"))
    (OUT / "data/regions.json").write_text(json.dumps({
        "regions": list(regions["REGIONS"].values()), "archive_end": regions["ARCHIVE_END"],
    }))
    for path in (OUT / "data").glob("*.json"):
        path.write_text(path.read_text().replace('"/data/', '"data/'))
    html = (SOURCE / "static/index.html").read_text()
    html = html.replace('="/static/', '="static/').replace('href="/"', 'href="./"')
    html = html.replace('<script defer src="static/observatory.js">',
                        '<script defer src="static/pages-api.js"></script>\n    <script defer src="static/observatory.js">')
    # Notes live in this browser on the static build, not on this computer (tests/test_pages.cjs checks the swap happened)
    local_notes = '<p>Saved on this computer. Included in Export.</p>'
    assert local_notes in html, 'the notes intro in index.html changed; update this replacement with it'
    html = html.replace(local_notes, '<p>Saved only in this browser. Export to keep a copy.</p>')
    (OUT / "index.html").write_text(html)
    shutil.copyfile(SOURCE / "static/evidence.html", OUT / "evidence.html")
    explorer = (SOURCE / "static/explorer.html").read_text()
    explorer = explorer.replace('<html lang="en">', '<html lang="en" data-delivery="static">')
    (OUT / "explorer.html").write_text(explorer)
    (OUT / ".nojekyll").touch()
    print(f"Built {OUT}")


if __name__ == "__main__":
    build()
