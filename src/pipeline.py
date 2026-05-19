"""
pipeline.py — Orchestration + terminal report + auto Excel export.

Chạy: python -m src.pipeline
"""
import logging
import os
import sys
import time
from datetime import date

# Ensure Unicode report symbols render correctly on Windows terminals
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from src.scrapers.itviec import fetch_itviec

def fetch_all() -> list:
    jobs = []

    # ITViec — Playwright + stealth
    try:
        jobs.extend(fetch_itviec())
    except Exception as e:
        print(f"  ITViec failed: {e}")

    # VietnamWorks — Algolia API (run --sniff once to set up credentials)
    try:
        from src.scrapers.vietnamworks import fetch_vietnamworks
        jobs.extend(fetch_vietnamworks())
    except FileNotFoundError:
        print("  VietnamWorks skipped — run: python -m src.scrapers.vietnamworks --sniff")
    except Exception as e:
        print(f"  VietnamWorks failed: {e}")

    # TopCV — Playwright + stealth
    try:
        from src.scrapers.topcv import fetch_topcv
        jobs.extend(fetch_topcv())
    except Exception as e:
        print(f"  TopCV failed: {e}")

    # CareerViet — requests + BeautifulSoup (no browser needed)
    try:
        from src.scrapers.careerviet import fetch_careerviet
        jobs.extend(fetch_careerviet())
    except Exception as e:
        print(f"  CareerViet failed: {e}")

    return jobs
from src.differential import compute_diff
from src.loader import (
    get_connection, fetch_active_hashes,
    insert_new_jobs, update_changed_jobs,
    mark_expired, touch_seen_jobs, write_refresh_log,
    query_new_today,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

DSN = os.getenv(
    "DATABASE_URL",
    "host=localhost port=5432 dbname=vnjobs user=pulse password=pulse"
)

# Excel output path — change this if you want it saved elsewhere
EXCEL_PATH = os.getenv("EXCEL_PATH", "C:\\vn-job-pulse\\jobs.xlsx")

# Grace period before a missing job is marked expired.
# A job absent from the latest scrape won't be expired until it hasn't been
# seen for this many consecutive days — guards against temporary scraper blips.
# Set to 0 to expire immediately (original behaviour).
EXPIRE_GRACE_DAYS = int(os.getenv("EXPIRE_GRACE_DAYS", "2"))

LINE = "-" * 62


def run_pipeline(dry_run: bool = False) -> dict:
    """
    dry_run=True: fetch + diff but write nothing to DB or Excel.
    """
    t0 = int(time.time() * 1000)
    logger.info("-" * 62)
    logger.info("VN Job Pulse — %s%s", date.today(), " [DRY RUN]" if dry_run else "")

    # 1. Fetch
    logger.info("[1/4] Fetching jobs from all sources...")
    incoming = fetch_all()
    if not incoming:
        raise RuntimeError("Fetcher returned 0 jobs — aborting")

    by_source: dict[str, int] = {}
    for j in incoming:
        by_source[j.source] = by_source.get(j.source, 0) + 1
    for src, count in sorted(by_source.items()):
        logger.info("       %-20s %d jobs", src, count)

    # 2. Load existing
    logger.info("[2/4] Loading existing active jobs from DB...")
    with get_connection(DSN) as conn:
        existing, existing_sources = fetch_active_hashes(conn)

    # 3. Diff — only treat a job as expired if its source actually ran this run.
    # Sources absent from by_source returned 0 jobs (scraper failed); their jobs
    # are left untouched so the grace period handles cleanup if they stay broken.
    logger.info("[3/4] Computing differential...")
    active_sources = set(by_source.keys())
    diff = compute_diff(incoming, existing, existing_sources, active_sources)

    if dry_run:
        _print_report(diff, duration_ms=0, dry_run=True)
        return {"status": "dry_run", **_diff_stats(diff)}

    # 4. Write to DB
    logger.info("[4/4] Writing to DB...")
    with get_connection(DSN) as conn:
        insert_new_jobs(conn, diff.new)
        update_changed_jobs(conn, diff.updated)
        n_expired = mark_expired(conn, diff.expired, grace_days=EXPIRE_GRACE_DAYS)
        touch_seen_jobs(conn, diff.skipped)
        duration_ms = int(time.time() * 1000) - t0
        write_refresh_log(conn, diff, duration_ms, actually_expired=n_expired)

    try:
        _print_report(diff, duration_ms, n_expired=n_expired)
    except Exception as e:
        logger.warning("Report print failed: %s", e)

    # 5. Auto-export to Excel
    logger.info("[5/5] Exporting to Excel...")
    try:
        export_to_excel(DSN, EXCEL_PATH)
        logger.info("Excel saved → %s", EXCEL_PATH)
    except Exception as e:
        logger.warning("Excel export failed: %s", e)
        logger.warning("Close jobs.xlsx if it's open, then re-run export manually.")

    return {"status": "success", "duration_ms": duration_ms, **_diff_stats(diff)}


def export_to_excel(dsn: str, path: str) -> None:
    """
    Export all jobs (active + expired) to a single 'Jobs' sheet.

    One sheet, all statuses, filter by the 'status' column in Excel.
    Notes and any other columns you add are preserved across runs by
    merging on URL from the previous file — they survive job expiry
    because the row is never deleted, just updated in place.
    """
    import pandas as pd
    import psycopg2

    sql = """
        SELECT
            status,
            source,
            title,
            company,
            location,
            salary_text                 AS salary,
            is_remote,
            array_to_string(tags, ', ') AS tags,
            url,
            posted_date,
            first_seen_at AT TIME ZONE 'UTC' AS first_seen_at,
            last_seen_at  AT TIME ZONE 'UTC' AS last_seen_at,
            expired_at    AT TIME ZONE 'UTC' AS expired_at
        FROM job_postings
        ORDER BY
            status = 'expired',
            first_seen_at DESC
    """
    conn = psycopg2.connect(dsn)
    with conn.cursor() as cur:
        cur.execute(sql)
        columns = [desc[0] for desc in cur.description]
        rows = cur.fetchall()
    conn.close()

    # ── Single query — all jobs, active first then expired ────────────────
    df = pd.DataFrame(rows, columns=columns)

    # Strip timezones — Excel cannot handle tz-aware datetimes
    for col in ["first_seen_at", "last_seen_at", "expired_at"]:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col]).dt.tz_localize(None)

    # ── Preserve user-added columns from the previous file ───────────────
    # Any column not in DB_COLUMNS is user data (notes, applied, rating…).
    # Merging by URL means notes survive expiry — the row stays, notes stay.
    DB_COLUMNS = {
        "status", "source", "title", "company", "location", "salary",
        "is_remote", "tags", "url", "posted_date",
        "first_seen_at", "last_seen_at", "expired_at",
    }
    if os.path.exists(path):
        try:
            df_old = pd.read_excel(path, sheet_name="Jobs")
            if "url" in df_old.columns:
                user_cols = [c for c in df_old.columns if c not in DB_COLUMNS]
                if user_cols:
                    df = df.merge(df_old[["url"] + user_cols], on="url", how="left")
                    logger.info("Preserved user columns %s", user_cols)
                else:
                    df["notes"] = ""
            else:
                df["notes"] = ""
        except Exception:
            df["notes"] = ""
    else:
        df["notes"] = ""

    # ── Write ─────────────────────────────────────────────────────────────
    # URLs stay as plain text — do NOT use =HYPERLINK() (causes Excel repair warnings)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Jobs")
        _format_sheet(writer.sheets["Jobs"], {
            "A": 10,  # status
            "B": 12,  # source
            "C": 45,  # title
            "D": 25,  # company
            "E": 15,  # location
            "F": 20,  # salary
            "G": 10,  # is_remote
            "H": 35,  # tags
            "I": 12,  # url
            "J": 14,  # posted_date
            "K": 20,  # first_seen_at
            "L": 20,  # last_seen_at
            "M": 20,  # expired_at
        }, header_color="1F4E79")

    n_active  = (df["status"] == "active").sum()
    n_expired = (df["status"] == "expired").sum()
    logger.info("Exported %d active + %d expired jobs to %s", n_active, n_expired, path)

def _format_sheet(ws, col_widths: dict, header_color: str = "1F4E79") -> None:
    """Apply consistent formatting to a worksheet."""
    from openpyxl.styles import PatternFill, Font, Alignment

    header_fill = PatternFill(start_color=header_color, end_color=header_color, fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", name="Arial", size=10)

    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 30

    for col, width in col_widths.items():
        ws.column_dimensions[col].width = width


def _print_report(diff, duration_ms: int, dry_run: bool = False, n_expired: int = None) -> None:
    actually_exp = n_expired if n_expired is not None else len(diff.expired)
    grace_held   = len(diff.expired) - actually_exp

    print()
    print(LINE)
    print(f"  {'[DRY RUN] ' if dry_run else ''}VN Job Pulse — daily report")
    print(LINE)
    print(f"  {'✦':3} NEW jobs today      {len(diff.new):>5}")
    print(f"  {'↺':3} Updated postings    {len(diff.updated):>5}")
    print(f"  {'✗':3} Expired / removed   {actually_exp:>5}")
    if grace_held > 0:
        print(f"  {'⏳':3} In grace window     {grace_held:>5}")
    print(f"  {'·':3} Unchanged (skipped) {len(diff.skipped):>5}")
    print(f"  {'Σ':3} Total fetched        {diff.total_fetched:>5}")
    if duration_ms:
        print(f"  {'⏱':3} Duration            {duration_ms:>4}ms")
    print(LINE)

    if diff.new:
        print("\n  NEW JOBS:")
        for j in sorted(diff.new, key=lambda x: x.source):
            tags_str = " + ".join(j.tags)
            remote   = " [remote]" if j.is_remote else ""
            salary   = f"  {j.salary_text}" if j.salary_text else ""
            print(f"  [{j.source:<14}] {j.title}")
            print(f"   {'':16} {j.company}{salary}{remote}")
            print(f"   {'':16} tags: {tags_str}")
            print(f"   {'':16} {j.url}")
            print()

    if diff.expired:
        print(f"\n  EXPIRED ({len(diff.expired)} jobs removed from boards):")
        for key in diff.expired[:5]:
            print(f"    - {key}")
        if len(diff.expired) > 5:
            print(f"    ... and {len(diff.expired)-5} more")
    print()


def _diff_stats(diff) -> dict:
    return {
        "total_fetched": diff.total_fetched,
        "total_new":     len(diff.new),
        "total_updated": len(diff.updated),
        "total_expired": len(diff.expired),
        "total_skipped": len(diff.skipped),
    }


if __name__ == "__main__":
    import sys
    dry = "--dry-run" in sys.argv
    run_pipeline(dry_run=dry)
