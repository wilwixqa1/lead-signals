"""Put everything collected so far into the Google Sheet, once.

The daily run only adds what it found that day. This loads the whole list (out/candidates_all.csv),
for the first time the sheet is connected or after the list has been re-judged. Leads Will has
already marked Send or Skip, or moved to In outreach, are respected exactly as on a daily run.

Run with:  python -m src.load_sheet     (or change load-sheet-now.txt on GitHub)
"""
from __future__ import annotations

import csv
import sys

from . import sheets
from .collectors import now_utc
from .run import OUT


def main() -> int:
    sheet = sheets.connect()
    if sheet is None:
        print("No sheet connected: the GOOGLE_SERVICE_ACCOUNT_JSON and LEADS_SHEET_ID secrets are not both set.")
        return 1
    with (OUT / "candidates_all.csv").open(newline="") as f:
        candidates = list(csv.DictReader(f))
    note, _ = sheet.sync(candidates, now_utc().strftime("%Y-%m-%d"))
    print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
