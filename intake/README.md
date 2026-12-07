# Intake folder

Drop a CSV file here and the next daily run judges every company in it, exactly like a company
from any other source. This is how lists from tools the script cannot read itself get in:
LinkedIn Sales Navigator, Clay, a conference attendee list, anything.

## The file

Any name ending in `.csv`. First line is the header. Only `company` is required.

| Column | What goes in it |
| --- | --- |
| `company` | The company's name |
| `website` | Its website, if known |
| `linkedin` | Its LinkedIn company page, if known |
| `note` | Anything useful: the list or search it came from, headcount, industry, why it stood out |
| `source` | Where it came from, as it should appear on the Stats tab. Defaults to `Sales Navigator` |

Example:

```
company,website,linkedin,note,source
Acme Pay,https://acmepay.com,https://www.linkedin.com/company/acme-pay,"Saved search: stablecoin payments, 11-50 people",Sales Navigator
```

## What happens

- Each file is read once. If a file is changed later, it is read again and only companies not seen
  before are added.
- A company already on the sheet from another source is not listed twice: the new source shows up
  as an extra signal on its row.
- Files are never deleted by the script.
