"""
loader.py — Tất cả PostgreSQL operations.
"""
import logging
from contextlib import contextmanager
from datetime import datetime, timezone

import psycopg2
import psycopg2.extras

from src.models import JobPosting, JobStatus
from src.differential import DiffResult

logger = logging.getLogger(__name__)


@contextmanager
def get_connection(dsn: str):
    conn = psycopg2.connect(dsn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fetch_active_hashes(conn) -> dict[str, str]:
    """
    Return {unique_key: content_hash} for all ACTIVE jobs.
    Active only — expired jobs are excluded from comparison.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT unique_key, content_hash FROM job_postings WHERE status = 'active'"
        )
        rows = cur.fetchall()
    result = {r[0]: r[1] for r in rows}
    logger.info("Loaded %d active job hashes from DB", len(result))
    return result


def insert_new_jobs(conn, jobs: list[JobPosting]) -> int:
    if not jobs:
        return 0
    sql = """
        INSERT INTO job_postings
            (source, external_id, unique_key, title, company, location,
             salary_text, url, is_remote, tags, status, content_hash, posted_date)
        VALUES
            (%(source)s, %(external_id)s, %(unique_key)s, %(title)s, %(company)s,
             %(location)s, %(salary_text)s, %(url)s, %(is_remote)s, %(tags)s,
             'active', %(content_hash)s, %(posted_date)s)
        ON CONFLICT (unique_key) DO UPDATE SET
            status       = 'active',
            title        = EXCLUDED.title,
            company      = CASE WHEN EXCLUDED.company NOT IN ('Unknown', '')
                             THEN EXCLUDED.company
                             ELSE job_postings.company END,
            location     = EXCLUDED.location,
            salary_text  = EXCLUDED.salary_text,
            url          = EXCLUDED.url,
            tags         = EXCLUDED.tags,
            content_hash = EXCLUDED.content_hash,
            last_seen_at = NOW(),
            expired_at   = NULL
        WHERE job_postings.status = 'expired'
    """
    rows = [_to_row(j) for j in jobs]
    with conn.cursor() as cur:
        psycopg2.extras.execute_batch(cur, sql, rows, page_size=100)
    logger.info("Inserted %d new jobs", len(rows))
    return len(rows)


def update_changed_jobs(conn, jobs: list[JobPosting]) -> int:
    if not jobs:
        return 0
    sql = """
        UPDATE job_postings SET
            title        = %(title)s,
            company      = %(company)s,
            location     = %(location)s,
            salary_text  = %(salary_text)s,
            url          = %(url)s,
            tags         = %(tags)s,
            content_hash = %(content_hash)s,
            last_seen_at = NOW(),
            status       = 'active'
        WHERE unique_key = %(unique_key)s
    """
    rows = [_to_row(j) for j in jobs]
    with conn.cursor() as cur:
        psycopg2.extras.execute_batch(cur, sql, rows, page_size=100)
    logger.info("Updated %d jobs", len(rows))
    return len(rows)


def mark_expired(conn, unique_keys: list[str]) -> int:
    if not unique_keys:
        return 0
    sql = """
        UPDATE job_postings SET
            status     = 'expired',
            expired_at = NOW()
        WHERE unique_key = ANY(%s)
          AND status = 'active'
    """
    with conn.cursor() as cur:
        cur.execute(sql, (unique_keys,))
        affected = cur.rowcount
    logger.info("Marked %d jobs as expired", affected)
    return affected


def touch_seen_jobs(conn, unique_keys: list[str]) -> None:
    """Update last_seen_at for unchanged jobs — confirms the posting is still live."""
    if not unique_keys:
        return
    sql = "UPDATE job_postings SET last_seen_at = NOW() WHERE unique_key = ANY(%s)"
    with conn.cursor() as cur:
        cur.execute(sql, (unique_keys,))


def write_refresh_log(conn, diff: DiffResult, duration_ms: int,
                      status: str = "success", error_msg: str = None) -> None:
    sql = """
        INSERT INTO refresh_log
            (total_fetched, total_new, total_updated, total_expired,
             total_skipped, duration_ms, status, error_msg)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """
    with conn.cursor() as cur:
        cur.execute(sql, (
            diff.total_fetched, len(diff.new), len(diff.updated),
            len(diff.expired), len(diff.skipped),
            duration_ms, status, error_msg,
        ))


def _to_row(j: JobPosting) -> dict:
    # Truncate to match VARCHAR column limits — prevents batch insert failures
    # when scrapers return unexpectedly long strings (e.g. ITViec company JS extraction)
    return {
        "source":       j.source[:30],
        "external_id":  j.external_id[:50],
        "unique_key":   j.unique_key[:100],
        "title":        j.title[:300],
        "company":      j.company[:200],
        "location":     (j.location or "")[:100],
        "salary_text":  j.salary_text[:100] if j.salary_text else None,
        "url":          j.url,
        "is_remote":    j.is_remote,
        "tags":         j.tags,
        "content_hash": j.content_hash(),
        "posted_date":  j.posted_date,
    }


# ── Useful query helpers ──────────────────────────────────────────────────────

def query_new_today(conn, limit: int = 50) -> list[dict]:
    """Jobs inserted in the last 24 hours — useful for a daily digest."""
    sql = """
        SELECT source, title, company, salary_text, tags, url, first_seen_at
        FROM job_postings
        WHERE status = 'active'
          AND first_seen_at >= NOW() - INTERVAL '24 hours'
        ORDER BY first_seen_at DESC
        LIMIT %s
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, (limit,))
        return cur.fetchall()


def query_by_tag(conn, tag: str, status: str = "active") -> list[dict]:
    """Example: query_by_tag(conn, 'data_engineer')"""
    sql = """
        SELECT source, title, company, salary_text, url, first_seen_at
        FROM job_postings
        WHERE status = %s AND %s = ANY(tags)
        ORDER BY first_seen_at DESC
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, (status, tag))
        return cur.fetchall()
