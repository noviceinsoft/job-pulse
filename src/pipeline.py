"""
pipeline.py — Orchestration + terminal report + auto Excel export.

Run: python -m src.pipeline
"""
import logging
import os
import time
from datetime import date

from src.differential import compute_diff
from src.loader import (
    get_connection, fetch_active_hashes,
    insert_new_jobs, update_changed_jobs,
    mark_expired, touch_seen_jobs, write_refresh_log,
)
from src.scrapers.itviec import fetch_itviec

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

# Excel output path — override with EXCEL_PATH env var
EXCEL_PATH = os.getenv("EXCEL_PATH", "jobs.xlsx")

LINE = "-" * 62


def fetch_all() -> list:
    jobs = []

    # ITViec — Playwright + stealth
    try:
        jobs.extend(fetch_itviec())
    except Exception as e:
        print(f"  ITViec failed: {e}")

    # VietnamWorks — open REST API (no browser, no credentials needed)
    try:
        from src.scrapers.vietnamworks import fetch_vietnamworks
        jobs.extend(fetch_vietnamworks())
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


def run_pipeline(dry_run: bool = False) -> dict:
    """
    dry_run=True: fetch + diff but write nothing to DB or Excel.
    """
    t0 = int(time.time() * 1000)
    logger.info("-" * 62)
    logger.info("VN Job Pulse -- %s%s", date.today(), " [DRY RUN]" if dry_run else "")

    logger.info("[1/5] Fetching jobs from all sources...")
    incoming = fetch_all()
    if not incoming:
        raise RuntimeError("Fetcher returned 0 jobs -- aborting")

    by_source: dict[str, int] = {}
    for j in incoming:
        by_source[j.source] = by_source.get(j.source, 0) + 1
    for src, count in sorted(by_source.items()):
        logger.info("       %-20s %d jobs", src, count)

    logger.info("[2/5] Loading existing active jobs from DB...")
    with get_connection(DSN) as conn:
        existing = fetch_active_hashes(conn)

    logger.info("[3/5] Computing differential...")
    diff = compute_diff(incoming, existing)

    if dry_run:
        _print_report(diff, duration_ms=0, dry_run=True)
        return {"status": "dry_run", **_diff_stats(diff)}

    logger.info("[4/5] Writing to DB...")
    with get_connection(DSN) as conn:
        insert_new_jobs(conn, diff.new)
        update_changed_jobs(conn, diff.updated)
        mark_expired(conn, diff.expired)
        touch_seen_jobs(conn, diff.skipped)
        duration_ms = int(time.time() * 1000) - t0
        write_refresh_log(conn, diff, duration_ms)

    try:
        _print_report(diff, duration_ms)
    except Exception as e:
        logger.warning("Report print failed: %s", e)

    logger.info("[5/5] Exporting to Excel...")
    try:
        export_to_excel(DSN, EXCEL_PATH)
        logger.info("Excel saved -> %s", EXCEL_PATH)
    except Exception as e:
        logger.warning("Excel export failed: %s", e)
        logger.warning("Close jobs.xlsx if it is open, then re-run export manually.")

    return {"status": "success", "duration_ms": duration_ms, **_diff_stats(diff)}


def export_to_excel(dsn: str, path: str) -> None:
    """
    Export jobs to Excel with 3 sheets:
      - Active    : today's live jobs (filterable, with notes)
      - History   : every event ever (new / updated / expired) with date
      - Snapshots : one tab per run date for easy day-by-day comparison
    """
    import pandas as pd
    import psycopg2
    from openpyxl.styles import PatternFill, Font, Alignment
    from datetime import date as date_type

    conn = psycopg2.connect(dsn)
    today_str = date_type.today().strftime("%Y-%m-%d")

    df_active = pd.read_sql("""
        SELECT
            source,
            title,
            company,
            location,
            salary_text             AS salary,
            is_remote,
            array_to_string(tags, ', ') AS tags,
            url,
            posted_date,
            first_seen_at AT TIME ZONE 'UTC' AS first_seen_at,
            last_seen_at  AT TIME ZONE 'UTC' AS last_seen_at
        FROM job_postings
        WHERE status = 'active'
        ORDER BY first_seen_at DESC
    """, conn)

    df_history = pd.read_sql("""
        SELECT
            source,
            title,
            company,
            status,
            array_to_string(tags, ', ') AS tags,
            url,
            first_seen_at AT TIME ZONE 'UTC' AS first_seen_at,
            last_seen_at  AT TIME ZONE 'UTC' AS last_seen_at,
            expired_at    AT TIME ZONE 'UTC' AS expired_at
        FROM job_postings
        ORDER BY first_seen_at DESC
    """, conn)

    conn.close()

    # Strip timezones — Excel does not support tz-aware datetimes
    for df in [df_active, df_history]:
        for col in ["first_seen_at", "last_seen_at"]:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col]).dt.tz_localize(None)
    if "expired_at" in df_history.columns:
        df_history["expired_at"] = pd.to_datetime(df_history["expired_at"]).dt.tz_localize(None)

    # Preserve user-added columns from previous Excel run
    DB_COLUMNS = {"source", "title", "company", "location", "salary",
                  "is_remote", "tags", "url", "posted_date",
                  "first_seen_at", "last_seen_at"}
    if os.path.exists(path):
        try:
            df_old = pd.read_excel(path, sheet_name="Active")
            if "url" in df_old.columns:
                user_cols = [c for c in df_old.columns if c not in DB_COLUMNS]
                if user_cols:
                    extra = df_old[["url"] + user_cols]
                    df_active = df_active.merge(extra, on="url", how="left")
                    logger.info("Preserved user columns %s", user_cols)
                else:
                    df_active["notes"] = ""
            else:
                df_active["notes"] = ""
        except Exception:
            df_active["notes"] = ""
    else:
        df_active["notes"] = ""

    df_snapshot = df_active.copy()
    df_snapshot["snapshot_date"] = today_str

    existing_sheets = {}
    if os.path.exists(path):
        try:
            xl = pd.ExcelFile(path)
            for sheet in xl.sheet_names:
                if sheet not in ("Active", "History") and sheet != today_str:
                    existing_sheets[sheet] = pd.read_excel(path, sheet_name=sheet)
        except Exception:
            pass

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df_active.to_excel(writer, index=False, sheet_name="Active")
        _format_sheet(writer.sheets["Active"], {
            "A": 12, "B": 45, "C": 25, "D": 15, "E": 20,
            "F": 10, "G": 35, "H": 12, "I": 14, "J": 20,
            "K": 20, "L": 30
        }, header_color="1F4E79")

        df_history.to_excel(writer, index=False, sheet_name="History")
        _format_sheet(writer.sheets["History"], {
            "A": 12, "B": 45, "C": 25, "D": 12, "E": 35,
            "F": 12, "G": 20, "H": 20, "I": 20
        }, header_color="375623")

        df_snapshot.to_excel(writer, index=False, sheet_name=today_str)
        _format_sheet(writer.sheets[today_str], {
            "A": 12, "B": 45, "C": 25, "D": 15, "E": 20,
            "F": 10, "G": 35, "H": 12, "I": 14, "J": 20,
            "K": 20, "L": 30
        }, header_color="7B3F00")

        for sheet_name, df_old_snap in existing_sheets.items():
            df_old_snap.to_excel(writer, index=False, sheet_name=sheet_name)
            _format_sheet(writer.sheets[sheet_name], {
                "A": 12, "B": 45, "C": 25, "D": 15, "E": 20,
                "F": 10, "G": 35, "H": 12
            }, header_color="7B3F00")

    logger.info("Exported %d active jobs + history to %s", len(df_active), path)


def _format_sheet(ws, col_widths: dict, header_color: str = "1F4E79") -> None:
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


def _print_report(diff, duration_ms: int, dry_run: bool = False) -> None:
    print()
    print(LINE)
    print(f"  {'[DRY RUN] ' if dry_run else ''}VN Job Pulse - daily report")
    print(LINE)
    print(f"  NEW jobs today      {len(diff.new):>5}")
    print(f"  Updated postings    {len(diff.updated):>5}")
    print(f"  Expired / removed   {len(diff.expired):>5}")
    print(f"  Unchanged (skipped) {len(diff.skipped):>5}")
    print(f"  Total fetched       {diff.total_fetched:>5}")
    if duration_ms:
        print(f"  Duration            {duration_ms:>4}ms")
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
