# BUGS.md — VN Job Pulse
> Known issues per scraper. Read before modifying any scraper.

---

## ITViec (`src/scrapers/itviec.py`)

### ⚠️ DO NOT CHANGE — confirmed working after many iterations

**Selectors (DevTools 2026-05-15):**
- Title: `h3[data-controller="utm-tracking"]` — NOT `<a>`, NOT `<h2>`
- URL: `data-url` attribute on h3 — NOT `href`
- Company: walk DOM, find `img[alt*="Logo"]`, strip " Vietnam Small Logo" from alt text
- 20 jobs pre-rendered in DOM — no scrolling needed

**Cloudflare bypass — do not simplify:**
- Requires `playwright-stealth`: `pip install playwright-stealth`
- Must use a **fresh browser context per query** — reusing context triggers Cloudflare after the first query
- Must `asyncio.sleep(3)` between queries

**Why these exist:**
- `a[data-controller="utm-tracking"]` finds 0 jobs (wrong tag — it's `h3`, not `a`)
- Reusing context → queries 2–5 return 0 (Cloudflare tracking)

**playwright-stealth API (v2.x+):**
```python
# CORRECT — apply to context before creating pages
await Stealth().apply_stealth_async(context)

# WRONG — old API, no longer exists
await stealth_async(page)
```

---

## TopCV (`src/scrapers/topcv.py`)

**Selectors (DevTools 2026-05-15):**
- Card: `.job-item-search-result`
- Job ID: `data-job-id` attribute
- Title: `h3.title a`
- Company: `a[href*="/cong-ty/"]`
- Salary: `[class*="salary"]` — take first line only (second line is location)

**City slugs confirmed:**
- HCM: `tai-ho-chi-minh-kl2` / `l2`
- Hanoi: `tai-ha-noi-kl1` / `l1`
- Da Nang: `tai-da-nang-kl8` / `l8`

---

## CareerViet (`src/scrapers/careerviet.py`)

**Selectors (DevTools 2026-05-15):**
- Card: `.job-item`
- Title: `a.job_link`
- Job ID: hex in URL — regex `\.([0-9A-F]{8})\.html`
- Company: `a.company-name`
- Salary: `[class*="salary"]` — strip "Luong:" prefix; treat "Canh tranh" as None

**City codes — confirmed:**
- HCM: `kl8` ✅
- Hanoi: `kl1` ✅
- Da Nang: `kl8` ✅

Verify other city code by searching on CareerViet and checking the URL before relying on unconfirmed codes.

---

## VietnamWorks (`src/scrapers/vietnamworks.py`)

**Approach: REST API — no browser, no credentials.**
- Endpoint: `POST https://ms.vietnamworks.com/job-search/v1.0/search`
- Payload: `{ query, hitsPerPage, page }`
- City filter is **client-side** — API returns all Vietnam, scraper filters by `cityName`

**Do NOT add Algolia code** — VietnamWorks no longer uses Algolia.

---

## Pipeline (`src/pipeline.py`)

**Excel timezone error**
- Symptom: `ValueError: Excel does not support datetimes with timezones`
- Fix: `df['col'].dt.tz_localize(None)` — already applied, do not remove

**Notes lost between runs**
- Fix: pipeline merges user-added columns by URL before writing — do not remove this logic

**Excel PermissionError**
- Symptom: `PermissionError: [Errno 13] Permission denied: jobs.xlsx`
- Fix: close `jobs.xlsx` in Excel before running

---

## Windows Task Scheduler

**Task doesn't run when PC was off at scheduled time:**
Settings tab → check *"Run task as soon as possible after a scheduled start is missed"*

**Task doesn't run on battery:**
Conditions tab → uncheck *"Start only if on AC power"*

**UnicodeEncodeError in log file:**
- Cause: Windows cmd log uses cp1252 — can't handle Unicode box-drawing characters
- Fix: use ASCII only in pipeline print output (already done — do not add Unicode symbols)
