"""results/index.html: the results page, in the frontieraievals.com design
system. The summary is inlined so the file opens from disk; it also falls back
to fetching summary.json when served."""
from __future__ import annotations

import json
from pathlib import Path

TEMPLATE = Path(__file__).with_name("ui_template.html")


def write_ui(summary: dict, path: Path) -> None:
    html = TEMPLATE.read_text()
    blob = json.dumps(summary).replace("</", "<\\/")
    html = html.replace("/*__SUMMARY__*/null", blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html)
