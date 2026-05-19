"""
tests/test_scrapers.py — Integration tests based on confirmed runs (2026-05-15).

These hit live websites. Results may vary day to day.
Thresholds are set conservatively (roughly 50% of observed minimum).

Run with:
    python -m pytest tests/test_scrapers.py -v
"""

import pytest
from datetime import date
from config import CITIES
from src.models import JobPosting


# ── Helpers ───────────────────────────────────────────────────────────────────

def assert_valid_posting(job: JobPosting):
    assert isinstance(job, JobPosting)
    assert job.title and len(job.title) > 3
    assert job.source in ("itviec", "vietnamworks", "topcv", "careerviet")
    assert job.url.startswith("http"), f"Invalid URL: {job.url}"
    assert isinstance(job.tags, list) and len(job.tags) > 0
    assert all(isinstance(t, str) for t in job.tags), "Tags must be plain strings"
    assert job.external_id and len(job.external_id) > 0
    assert isinstance(job.posted_date, date)
    assert isinstance(job.is_remote, bool)


def _city_keywords():
    """Collect all location keywords from active CITIES config."""
    return [kw for city in CITIES for kw in city.get("vietnamworks_keywords", [])]


# ── VietnamWorks ──────────────────────────────────────────────────────────────
# API: POST ms.vietnamworks.com/job-search/v1.0/search — no auth needed
# Confirmed 2026-05-15: 46 HCM jobs across 5 queries

class TestVietnamWorks:
    @pytest.fixture(scope="class")
    def jobs(self):
        from src.scrapers.vietnamworks import fetch_vietnamworks
        return fetch_vietnamworks()

    def test_returns_minimum_jobs(self, jobs):
        assert len(jobs) >= 20, f"Expected >=20 jobs, got {len(jobs)}"

    def test_all_postings_valid(self, jobs):
        for job in jobs:
            assert_valid_posting(job)

    def test_urls_are_vietnamworks(self, jobs):
        for job in jobs:
            assert "vietnamworks.com" in job.url

    def test_no_duplicate_jobs(self, jobs):
        ids = [j.unique_key for j in jobs]
        assert len(ids) == len(set(ids))

    def test_results_in_target_city(self, jobs):
        """All results must match the configured city filter."""
        keywords = _city_keywords()
        if not keywords:
            return  # ALL_VIETNAM — no filter applied
        non_city = [
            j.location for j in jobs
            if j.location and not any(kw in j.location.lower() for kw in keywords)
        ]
        assert len(non_city) == 0, f"Found jobs outside target city: {non_city[:3]}"


# ── CareerViet ────────────────────────────────────────────────────────────────
# Method: requests + BeautifulSoup, no browser needed
# Confirmed 2026-05-15: 31 HCM jobs across 5 queries

class TestCareerViet:
    @pytest.fixture(scope="class")
    def jobs(self):
        from src.scrapers.careerviet import fetch_careerviet
        return fetch_careerviet()

    def test_returns_minimum_jobs(self, jobs):
        assert len(jobs) >= 10, f"Expected >=10 jobs, got {len(jobs)}"

    def test_all_postings_valid(self, jobs):
        for job in jobs:
            assert_valid_posting(job)

    def test_urls_are_careerviet(self, jobs):
        for job in jobs:
            assert "careerviet.vn" in job.url

    def test_no_duplicate_jobs(self, jobs):
        ids = [j.unique_key for j in jobs]
        assert len(ids) == len(set(ids))

    def test_job_ids_are_hex(self, jobs):
        """CareerViet job IDs are hex strings extracted from URL."""
        import re
        for job in jobs:
            assert re.match(r"^[0-9A-Fa-f]+$", job.external_id), \
                f"Expected hex ID, got: {job.external_id}"


# ── TopCV ─────────────────────────────────────────────────────────────────────
# Method: Playwright + stealth, 50 cards per page
# Confirmed 2026-05-15: 90 HCM jobs across 5 queries
# City filter baked into URL — results should be city-specific

class TestTopCV:
    @pytest.fixture(scope="class")
    def jobs(self):
        from src.scrapers.topcv import fetch_topcv
        return fetch_topcv(headless=True)

    def test_returns_minimum_jobs(self, jobs):
        assert len(jobs) >= 30, f"Expected >=30 jobs, got {len(jobs)}"

    def test_all_postings_valid(self, jobs):
        for job in jobs:
            assert_valid_posting(job)

    def test_urls_are_topcv(self, jobs):
        for job in jobs:
            assert "topcv.vn" in job.url

    def test_job_ids_are_numeric(self, jobs):
        for job in jobs:
            assert job.external_id.isdigit(), f"Expected numeric ID: {job.external_id}"

    def test_no_duplicate_jobs(self, jobs):
        ids = [j.unique_key for j in jobs]
        assert len(ids) == len(set(ids))


# ── ITViec ────────────────────────────────────────────────────────────────────
# Method: Playwright + stealth, fresh context per query (Cloudflare bypass)
# Confirmed 2026-05-15: 49 HCM jobs across 5 queries

class TestITViec:
    @pytest.fixture(scope="class")
    def jobs(self):
        from src.scrapers.itviec import fetch_itviec
        return fetch_itviec(headless=True)

    def test_returns_jobs(self, jobs):
        assert len(jobs) >= 10, f"Expected >=10 jobs, got {len(jobs)}"

    def test_all_postings_valid(self, jobs):
        for job in jobs:
            assert_valid_posting(job)

    def test_urls_are_itviec(self, jobs):
        for job in jobs:
            assert "itviec.com" in job.url

    def test_urls_have_no_tracking_params(self, jobs):
        for job in jobs:
            assert "lab_feature" not in job.url, f"Tracking param in URL: {job.url}"

    def test_no_duplicate_jobs(self, jobs):
        ids = [j.unique_key for j in jobs]
        assert len(ids) == len(set(ids))
