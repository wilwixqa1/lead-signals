# lead-signals

Finds companies worth contacting, once a day, and writes them to a list.

## What happens each morning

1. **Collect.** The script visits every source in `config/sources.yaml` (funding lists, news feeds,
   the YC directory, SEC filings, partner directories, accelerator pages) and asks each for what is new.
2. **Remember.** Anything seen on an earlier day is dropped, using the list in `data/seen.json`.
   A company that shows up again from a different source is kept and marked as a repeat signal.
3. **Filter.** News headlines must mention a topic word and an event word from `config/filters.yaml`.
   Competitors and known customers are removed.
4. **Judge.** If a Claude API key is set, Claude judges in two passes against `config/rubric.md`:
   a quick pass on the one-line description, then, for what survives, a final pass after the script
   has read the company's website (or the article) and searched the site's code for wallet-provider
   names. Finalists whose source gives no website have it looked up by web search, and every
   finalist gets a web search for a wallet provider it already uses (case studies, docs, help centres).
   Without a key, candidates stay "Unjudged".
5. **Write.** Results go to the `out` folder.

## Where to look

| File | What it is |
| --- | --- |
| `out/health.md` | Which sources answered today and which failed, with counts |
| `out/candidates_latest.csv` | Today's candidates |
| `out/candidates_all.csv` | Every candidate so far, one running list |
| `out/dropped_latest.csv` | What the word filters removed today, for auditing |
| `out/samples/` | The first part of the response from each source that failed |

## What to edit

| To change | Edit |
| --- | --- |
| Add, remove or fix a source | `config/sources.yaml` |
| Keywords, competitor list, customer list | `config/filters.yaml` |
| What counts as a good lead | `config/rubric.md` |
| Time of the daily run | `.github/workflows/daily.yml` |

## The leads sheet

When the two Google secrets are set (`GOOGLE_SERVICE_ACCOUNT_JSON`, `LEADS_SHEET_ID`), each run also updates a Google Sheet:

| Tab | What it holds |
| --- | --- |
| New leads | Leads not acted on yet, strongest first. Column A is a Send / Skip dropdown. |
| In outreach | Leads marked Send. A fresh signal on one of these is flagged in its first column. |
| Archive | Leads marked Skip, and leads the judge rejected, each with the reason. |
| Intake | Companies added by hand. The next run judges them and marks the row as picked up. |

A reason typed next to a Skip is saved to `config/rubric_feedback.md` and shown to the judge from then on.
Tested against a stand-in only (`tests/test_sheet.py`); it has not yet written to a real Google Sheet.

## Not built yet

- X and Grok searches
- Pushing approved leads into Clay

## Re-judging after a rubric change

Change `rejudge-now.txt` (any edit) and push. GitHub re-judges every row in `out/candidates_all.csv`
with the current rubric and writes `out/rejudge_report.md`.

## Running it by hand

On GitHub: Actions, "Daily lead run", Run workflow.
On a computer: `pip install -r requirements.txt`, then `python -m src.run`.
Offline tests: `python -m unittest discover tests -v`.
