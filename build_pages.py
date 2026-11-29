"""Write the GitHub Pages site from one EMSA snapshot.

The published page only reads docs/board.json. It never calls the EMSA portal.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import requests

from emsa import load_u15_board

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"


def write_site(board: dict) -> None:
    board.pop("cached", None)
    static_dir = DOCS / "static"
    if static_dir.exists():
        shutil.rmtree(static_dir)
    static_dir.mkdir(parents=True)
    for name in ("dashboard.js", "dashboard.css"):
        shutil.copy(ROOT / "static" / name, static_dir / name)

    html = (ROOT / "templates" / "index.html").read_text()
    html = html.replace('href="/static/', 'href="static/')
    html = html.replace('src="/static/', 'src="static/')
    html = html.replace(
        "Standings and recent scores for every published club tier, side by side.",
        "Standings and recent scores for every published club tier. Updated Saturday evenings from a saved snapshot.",
    )
    html = html.replace(
        "<body>",
        '<body>\n  <script>window.BOARD_URL = "board.json";</script>',
        1,
    )
    DOCS.mkdir(exist_ok=True)
    (DOCS / "index.html").write_text(html)
    (DOCS / "board.json").write_text(json.dumps(board, separators=(",", ":")))
    (DOCS / ".nojekyll").write_text("")
    print(f"Wrote {DOCS / 'board.json'} ({len(board.get('divisions') or [])} divisions)", flush=True)


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--from-url":
        response = requests.get(sys.argv[2], timeout=120)
        response.raise_for_status()
        board = response.json()
    elif len(sys.argv) >= 3 and sys.argv[1] == "--from-file":
        board = json.loads(Path(sys.argv[2]).read_text())
    else:
        board = load_u15_board()
    write_site(board)


if __name__ == "__main__":
    main()
