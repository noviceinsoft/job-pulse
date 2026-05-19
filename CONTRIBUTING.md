# Adding a New Scraper

## File structure

Create `src/scrapers/yoursite.py` using this structure:

```python
"""
scrapers/yoursite.py

Confirmed selectors (DevTools YYYY-MM-DD):
  - Card:    .job-item
  - Title:   h2 a
  - Job ID:  numeric in URL
  - Company: .company-name
  - Salary:  [class*="salary"]
"""

from config import SEARCH_KEYWORDS, CITIES
from src.classifier import classify
from src.models import JobPosting


def fetch_yoursite() -> list[JobPosting]:
    postings = {}
    for city in CITIES:
        for keyword in SEARCH_KEYWORDS:
            slug = keyword.replace(" ", "-")
            # fetch pages, parse cards...
            for card in cards:
                posting = _parse_card(card)
                if posting:
                    postings.setdefault(posting.unique_key, posting)
    return list(postings.values())


def _parse_card(card, today) -> JobPosting | None:
    title = ...
    tags  = classify(title)
    if not tags:
        return None   # not a tracked role — drop it

    return JobPosting(
        source="yoursite",
        external_id=...,   # stable ID for deduplication
        title=title,
        company=...,
        location=...,
        url=...,
        tags=tags,
        posted_date=today,
        salary_text=...,   # raw string or None
        is_remote=False,
    )
```

## Register in pipeline.py

Add inside `fetch_all()`:

```python
try:
    from src.scrapers.yoursite import fetch_yoursite
    jobs.extend(fetch_yoursite())
except Exception as e:
    print(f"  YourSite failed: {e}")
```

## Decide: requests or Playwright?

Test in cmd:
```cmd
python -c "import requests; r = requests.get('https://yoursite.vn/search?q=data+engineer', headers={'User-Agent': 'Mozilla/5.0'}); print(r.status_code, 'jobs' in r.text)"
```

| Result | Use |
|---|---|
| 200, job titles in response text | `requests` + BeautifulSoup — see `careerviet.py` |
| 200, but no job titles in text | Playwright — see `topcv.py` |
| 403 / 429 | Playwright + stealth — see `itviec.py` |

## Test standalone first

```cmd
python -m src.scrapers.yoursite
python -m src.pipeline --dry-run
```
