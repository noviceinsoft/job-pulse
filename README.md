# VN Job Pulse

Daily pipeline that scrapes IT job postings from 4 Vietnamese job boards, tracks what's new, updated, or expired, and exports everything to Excel.

**Sites:** ITViec · VietnamWorks · TopCV · CareerViet  
**Output:** `jobs.xlsx` — Active jobs, full history, and a daily snapshot tab

---

## How to Use

**Step 1 — Open `config.py`** in your project folder with any text editor (Notepad is fine).

**Step 2 — Change the search keywords and city.**

Find `SEARCH_KEYWORDS` and replace the list with the roles you want to track. Find `CITIES` at the bottom and set your target city. For example, to search for Designer jobs in Hanoi:

```python
SEARCH_KEYWORDS = [
    "designer",
    "ui designer",
    "ux designer",
]

...

CITIES = [HANOI]   # options: HO_CHI_MINH, HANOI, DA_NANG, ALL_VIETNAM
```

**Step 3 — Save the file.** No other changes needed.

**Step 4 — Run the pipeline:**
```cmd
python -m src.pipeline
```

Open `jobs.xlsx` to see your results.

> To add more job sites, see [CONTRIBUTING.md](CONTRIBUTING.md).

> **Note on ROLES:** The `ROLES` section in `config.py` controls how results are tagged in the database. If you add a new keyword, add a matching entry under `ROLES` too — otherwise matching jobs will be silently dropped. The file has comments showing exactly how.

---

## Setup (one-time)

### 1. Install Python 3.10+
Download from [python.org](https://python.org/downloads).  
⚠️ Check **"Add Python to PATH"** on the first installer screen.

### 2. Install PostgreSQL 17
Download from [postgresql.org](https://postgresql.org/download/windows).  
Set the password to `pulse` during install to match the default config.

### 3. Create the database
Open **SQL Shell (psql)**, press Enter through all prompts, then run:
```sql
CREATE DATABASE vnjobs;
CREATE USER pulse WITH PASSWORD 'pulse';
GRANT ALL PRIVILEGES ON DATABASE vnjobs TO pulse;
```

### 4. Run the schema + grant permissions
Open a regular cmd window in your project folder, then run:
```cmd
"C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -d vnjobs -f sql\init.sql
"C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -d vnjobs -c "GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO pulse;"
"C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -d vnjobs -c "GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO pulse;"
```
⚠️ Run as `postgres` (superuser), not as `pulse`.
upto your PostgreSQL version, it can be 16, 17, 18 or newest version

### 5. Install Python dependencies
```cmd
python -m pip install -r requirements.txt
python -m playwright install chromium
```

### 6. Test run
```cmd
python -m src.pipeline --dry-run
```

---

## Daily Usage

```cmd
python -m src.pipeline
```

Open `jobs.xlsx` to see results. The file has three sheets:

| Sheet | Purpose |
|---|---|
| `Active` | Today's live jobs — add notes here, they're preserved on next run |
| `History` | Every job ever — new, updated, expired with dates |
| `YYYY-MM-DD` | Daily snapshot — one new tab added per run |

> ⚠️ Close `jobs.xlsx` before running the pipeline or the export will fail.

---

## Auto-Schedule (Windows)

Run `schedule.bat` once, then open **Task Scheduler** and adjust two settings:

**Settings tab:** check *"Run task as soon as possible after a scheduled start is missed"*  
**Conditions tab:** uncheck *"Start the task only if the computer is on AC power"*

Check the last run log:
```cmd
type pipeline.log
```

---

## Project Structure

```
vn-job-pulse/
├── config.py                # Edit this — keywords, roles, city
├── src/
│   ├── pipeline.py          # Orchestrates everything
│   ├── classifier.py        # Tags jobs using config.ROLES
│   ├── differential.py      # Detects new / updated / expired
│   ├── loader.py            # All PostgreSQL read/write
│   ├── models.py            # JobPosting dataclass
│   └── scrapers/
│       ├── itviec.py        # Playwright + stealth
│       ├── vietnamworks.py  # REST API — no browser needed
│       ├── topcv.py         # Playwright + stealth
│       └── careerviet.py    # requests + BeautifulSoup
├── sql/
│   └── init.sql             # Run once to create tables
├── tests/
│   ├── test_pipeline.py     # Unit tests — classifier + differential
│   └── test_scrapers.py     # Integration tests — hits live sites
├── schedule.bat             # Register Windows Task Scheduler
└── requirements.txt
```

---

## How It Works

Each run, the pipeline fetches all matching jobs and computes a SHA-256 hash of each posting's content (title, company, salary, tags). It then compares against what's in the database:

| Situation | Action |
|---|---|
| Job not in DB | INSERT — shown as NEW |
| Same job, different hash | UPDATE — salary or title changed |
| Was in DB, missing today | Mark EXPIRED |
| Same hash | Touch `last_seen_at` only |

---

## Commands

| What | Command |
|---|---|
| Full pipeline | `python -m src.pipeline` |
| Dry run (no DB writes) | `python -m src.pipeline --dry-run` |
| Test ITViec | `python -m src.scrapers.itviec --show` |
| Test VietnamWorks | `python -m src.scrapers.vietnamworks` |
| Test TopCV | `python -m src.scrapers.topcv --show` |
| Test CareerViet | `python -m src.scrapers.careerviet` |
| Run tests | `python -m pytest tests/ -v` |
| Connect to DB | `"C:\Program Files\PostgreSQL\17\bin\psql.exe" -U pulse -d vnjobs` |

---

## Adding a New Scraper

See [CONTRIBUTING.md](CONTRIBUTING.md).
