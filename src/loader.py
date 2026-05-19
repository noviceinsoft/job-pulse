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


def fetch_active_hashes(conn) -> tuple[dict[str, str], dict[str, str]]:
    """
    Returns two dicts for all ACTIVE jobs:
        hashes:  {unique_key: content_hash}  — for change detection
        sources: {unique_key: source}         — for per-source expiry logic

    Expired jobs are excluded — they don't participate in the diff.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT unique_key, content_hash, source FROM job_postings WHERE status = 'active'"
        )
        rows = cur.fetchall()
    hashes  = {r[0]: r[1] for r in rows}
    sources = {r[0]: r[2] for r in rows}
    logger.info("Loaded %d active job hashes from DB", len(hashes))
    return hashes, sources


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


def mark_expired(conn, unique_keys: list[str], grace_days: int = 0) -> int:
    """
    Expire active jobs whose unique_key is in *unique_keys*.

    grace_days > 0: only expire a job if it hasn't been seen for at least
    that many days.  Protects against false expiries caused by temporary
    scraper failures — a job must be absent for the full grace window before
    it's marked expired.

    grace_days = 0 (default): expire immediately, original behaviour.
    """
    if not unique_keys:
        return 0
    # When grace_days=0 the interval collapses to 0 seconds, so
    # last_seen_at < NOW() is always true → all keys expire immediately.
    sql = """
        UPDATE job_postings SET
            status     = 'expired',
            expired_at = NOW()
        WHERE unique_key = ANY(%s)
          AND status     = 'active'
          AND last_seen_at < NOW() - (%s * INTERVAL '1 day')
    """
    with conn.cursor() as cur:
        cur.execute(sql, (unique_keys, grace_days))
        affected = cur.rowcount
    logger.info("Marked %d jobs as expired (grace=%d days)", affected, grace_days)
    return affected


def touch_seen_jobs(conn, unique_keys: list[str]) -> None:
    """Cập nhật last_seen_at cho jobs không thay đổi — để biết job vẫn còn live."""
    if not unique_keys:
        return
    sql = "UPDATE job_postings SET last_seen_at = NOW() WHERE unique_key = ANY(%s)"
    with conn.cursor() as cur:
        cur.execute(sql, (unique_keys,))


def write_refresh_log(conn, diff: DiffResult, duration_ms: int,
                      status: str = "success", error_msg: str = None,
                      actually_expired: int = None) -> None:
    """
    actually_expired: the real DB row count from mark_expired().
    Falls back to len(diff.expired) when not provided (e.g. dry-run callers),
    but callers that run mark_expired() should always pass the real count so
    the log isn't inflated by grace-period candidates that weren't expired yet.
    """
    expired_count = actually_expired if actually_expired is not None else len(diff.expired)
    sql = """
        INSERT INTO refresh_log
            (total_fetched, total_new, total_updated, total_expired,
             total_skipped, duration_ms, status, error_msg)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """
    with conn.cursor() as cur:
        cur.execute(sql, (
            diff.total_fetched, len(diff.new), len(diff.updated),
            expired_count, len(diff.skipped),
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
        "tags":         list(j.tags),
        "content_hash": j.content_hash(),
        "posted_date":  j.posted_date,
    }


# ── Useful query helpers ──────────────────────────────────────────────────────

def query_new_today(conn, limit: int = 50) -> list[dict]:
    """Jobs được insert trong 24 giờ qua — dùng cho daily digest."""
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
    """VD: query_by_tag(conn, 'data_engineer')"""
    sql = """
        SELECT source, title, company, salary_text, url, first_seen_at
        FROM job_postings
        WHERE status = %s AND %s = ANY(tags)
        ORDER BY first_seen_at DESC
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, (status, tag))
        return cur.fetchall()
