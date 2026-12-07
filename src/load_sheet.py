"""Put everything collected so far into the Google Sheet, once.

The daily run only adds what it found that day. This loads the whole list (out/candidates_all.csv),
for the first time the sheet is connected or after the list has been re-judged. Leads Will has
already marked Send or Skip, or moved to In outreach, are kept, and so are his notes.
The outcome is written to out/sheet_load.md.

Run with:  python -m src.load_sheet     (or change load-sheet-now.txt on GitHub)
"""
from __future__ import annotations

import csv
import sys
import traceback

from . import sheets
from .collectors import now_utc
from .run import OUT


def main() -> int:
    report = OUT / "sheet_load.md"
    try:
        sheet = sheets.connect()
        if sheet is None:
            text = "Not loaded: the GOOGLE_SERVICE_ACCOUNT_JSON and LEADS_SHEET_ID secrets are not both set."
        else:
            with (OUT / "candidates_all.csv").open(newline="") as f:
                candidates = list(csv.DictReader(f))
            text = sheet.reload(candidates, now_utc().strftime("%Y-%m-%d"))
            if sheet.rearranged:
                text += f". Columns put in the current order on: {', '.join(sheet.rearranged)}"
    except Exception:  # noqa: BLE001 - written to the report so the cause can be read afterwards
        text = "FAILED\n\n```\n" + traceback.format_exc()[-3000:] + "\n```"
    report.write_text(f"# Sheet load, {now_utc():%Y-%m-%d %H:%M} UTC\n\n{text}\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
