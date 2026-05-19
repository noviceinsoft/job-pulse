"""tests/test_pipeline.py"""
import pytest
from datetime import date
from src.models import JobPosting
from src.classifier import classify, is_relevant
from src.differential import compute_diff, DiffResult


# ── Helpers ───────────────────────────────────────────────────────────────────

def make_job(ext_id, title, company="TestCo", source="itviec", salary=None) -> JobPosting:
    tags = classify(title)
    return JobPosting(
        source=source, external_id=ext_id, title=title,
        company=company, location="HCM", url=f"https://example.com/{ext_id}",
        tags=tags, salary_text=salary,
    )


# ── Classifier ────────────────────────────────────────────────────────────────

class TestClassifier:
    def test_data_engineer_detected(self):
        tags = classify("Senior Data Engineer (Python/Airflow)")
        assert "data_engineer" in tags
        assert "python_required" in tags

    def test_project_manager_detected(self):
        tags = classify("IT Project Manager - Fintech")
        assert "project_manager" in tags

    def test_scrum_master_detected(self):
        tags = classify("Scrum Master / Agile Coach")
        assert "scrum_master" in tags

    def test_delivery_manager_detected(self):
        assert "delivery_manager" in classify("Service Delivery Manager APAC")

    def test_irrelevant_job_filtered(self):
        assert not is_relevant("Graphic Designer")
        assert not is_relevant("Sales Executive - FMCG")
        assert not is_relevant("Accountant")

    def test_multiple_tags_on_one_job(self):
        tags = classify("Data Engineer - Python/SQL Required")
        assert "data_engineer" in tags
        assert "python_required" in tags

    def test_case_insensitive(self):
        assert "scrum_master" in classify("SCRUM MASTER - BANKING")
        assert "project_manager" in classify("project manager")


# ── Differential ──────────────────────────────────────────────────────────────

class TestDifferential:
    def test_first_run_all_new(self):
        jobs   = [make_job("J1", "Data Engineer"), make_job("J2", "Project Manager")]
        result = compute_diff(jobs, existing={})
        assert len(result.new) == 2
        assert len(result.expired) == 0
        assert len(result.skipped) == 0

    def test_unchanged_job_skipped(self):
        job      = make_job("J1", "Data Engineer")
        existing = {job.unique_key: job.content_hash()}
        result   = compute_diff([job], existing)
        assert len(result.skipped) == 1
        assert len(result.new) == 0

    def test_salary_change_triggers_update(self):
        old      = make_job("J1", "Data Engineer", salary="15-20 trieu")
        new      = make_job("J1", "Data Engineer", salary="20-28 trieu")
        existing = {old.unique_key: old.content_hash()}
        result   = compute_diff([new], existing)
        assert len(result.updated) == 1
        assert result.updated[0].salary_text == "20-28 trieu"

    def test_missing_job_marked_expired(self):
        old_job  = make_job("J1", "Data Engineer")
        existing = {old_job.unique_key: old_job.content_hash()}
        result   = compute_diff([], existing)
        assert old_job.unique_key in result.expired

    def test_mixed_scenario(self):
        j1 = make_job("J1", "Data Engineer")
        j2 = make_job("J2", "Project Manager")
        j3_old = make_job("J3", "Scrum Master", salary="15 trieu")
        j3_new = make_job("J3", "Scrum Master", salary="20 trieu")
        j4     = make_job("J4", "Delivery Manager")
        j5     = make_job("J5", "Data Engineer")

        existing = {
            j1.unique_key:     j1.content_hash(),
            j2.unique_key:     j2.content_hash(),
            j3_old.unique_key: j3_old.content_hash(),
            j5.unique_key:     j5.content_hash(),
        }
        result = compute_diff([j1, j2, j3_new, j4], existing)

        assert len(result.new)     == 1  # J4
        assert len(result.updated) == 1  # J3
        assert len(result.expired) == 1  # J5
        assert len(result.skipped) == 2  # J1, J2

    def test_idempotent_second_run(self):
        jobs  = [make_job("J1", "Data Engineer"), make_job("J2", "Project Manager")]
        diff1 = compute_diff(jobs, {})
        stored = {j.unique_key: j.content_hash() for j in diff1.new}
        diff2 = compute_diff(jobs, stored)
        assert len(diff2.new)     == 0
        assert len(diff2.updated) == 0
        assert len(diff2.expired) == 0
        assert len(diff2.skipped) == 2


# ── Config wiring ─────────────────────────────────────────────────────────────

class TestConfig:
    def test_every_keyword_has_matching_role(self):
        """Every keyword in SEARCH_KEYWORDS must match at least one ROLES entry.
        If this fails: add a matching entry to ROLES in config.py for that keyword,
        otherwise the scraper will fetch results but drop them all silently."""
        from config import SEARCH_KEYWORDS
        from src.classifier import classify
        for kw in SEARCH_KEYWORDS:
            tags = classify(kw)
            assert len(tags) > 0, (
                f"Keyword '{kw}' is in SEARCH_KEYWORDS but matches no ROLES pattern. "
                f"Add it to ROLES in config.py."
            )

    def test_roles_tag_names_are_valid(self):
        """Tag names must be lowercase with underscores — they are stored as-is in the DB."""
        import re
        from config import ROLES
        for tag in ROLES:
            assert re.match(r"^[a-z][a-z0-9_]*$", tag), (
                f"Invalid tag name '{tag}' in ROLES — "
                f"must be lowercase letters, digits, and underscores only."
            )


# ── Tags are plain strings ────────────────────────────────────────────────────

class TestTagTypes:
    def test_classify_returns_strings(self):
        tags = classify("Senior Data Engineer")
        assert len(tags) > 0
        assert all(isinstance(t, str) for t in tags), \
            f"Tags must be plain strings, got: {[type(t) for t in tags]}"

    def test_jobposting_tags_are_strings(self):
        job = make_job("J1", "Data Engineer")
        assert all(isinstance(t, str) for t in job.tags), \
            "JobPosting.tags must be list[str]"

    def test_content_hash_stable_with_string_tags(self):
        """content_hash must not crash — tags are str, not Enum."""
        job = make_job("J1", "Data Engineer")
        h = job.content_hash()
        assert isinstance(h, str) and len(h) == 64


# ── Loader serialization ──────────────────────────────────────────────────────

class TestLoader:
    def test_to_row_truncates_long_fields(self):
        """_to_row must truncate oversized strings to match VARCHAR column limits."""
        from src.loader import _to_row
        job = JobPosting(
            source="itviec",
            external_id="x" * 100,
            title="t" * 400,
            company="c" * 300,
            location="l" * 200,
            url="https://example.com",
            tags=["data_engineer"],
            posted_date=date.today(),
        )
        row = _to_row(job)
        assert len(row["external_id"]) <= 50,  "external_id exceeds VARCHAR(50)"
        assert len(row["title"])       <= 300,  "title exceeds VARCHAR(300)"
        assert len(row["company"])     <= 200,  "company exceeds VARCHAR(200)"
        assert len(row["location"])    <= 100,  "location exceeds VARCHAR(100)"

    def test_to_row_tags_are_list_of_strings(self):
        from src.loader import _to_row
        job = make_job("J1", "Data Engineer")
        row = _to_row(job)
        assert isinstance(row["tags"], list)
        assert all(isinstance(t, str) for t in row["tags"])

    def test_to_row_none_salary_stays_none(self):
        from src.loader import _to_row
        job = make_job("J1", "Data Engineer", salary=None)
        assert _to_row(job)["salary_text"] is None

    def test_to_row_unique_key_matches_posting(self):
        from src.loader import _to_row
        job = make_job("J1", "Data Engineer")
        row = _to_row(job)
        assert row["unique_key"] == job.unique_key
