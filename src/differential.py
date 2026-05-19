"""
differential.py — Logic so sánh, phát hiện job mới / cập nhật / hết hạn.

Ba trạng thái (phức tạp hơn stock example vì job có thể BIẾN MẤT):
  NEW     — key chưa tồn tại trong DB
  UPDATED — key đã có nhưng content_hash khác (title/salary đổi)
  EXPIRED — key có trong DB nhưng không xuất hiện trong lần fetch này

EXPIRED là điểm khác biệt quan trọng so với stock:
  Giá cổ phiếu luôn tồn tại — chỉ có thay đổi giá trị
  Job posting có thể bị xóa — cần phát hiện và đánh dấu
"""
import logging
from dataclasses import dataclass, field
from src.models import JobPosting

logger = logging.getLogger(__name__)


@dataclass
class DiffResult:
    new:     list[JobPosting] = field(default_factory=list)
    updated: list[JobPosting] = field(default_factory=list)
    expired: list[str]        = field(default_factory=list)   # list of unique_keys
    skipped: list[str]        = field(default_factory=list)   # unchanged

    @property
    def total_fetched(self) -> int:
        return len(self.new) + len(self.updated) + len(self.skipped)

    def summary(self) -> str:
        return (
            f"fetched={self.total_fetched} | "
            f"new={len(self.new)} | "
            f"updated={len(self.updated)} | "
            f"expired={len(self.expired)} | "
            f"skipped={len(self.skipped)}"
        )


def compute_diff(
    incoming: list[JobPosting],
    existing: dict[str, str],                   # {unique_key: content_hash} from DB
    existing_sources: dict[str, str] | None = None,  # {unique_key: source} from DB
    active_sources: set[str] | None = None,          # sources that returned > 0 jobs
) -> DiffResult:
    """
    Compare incoming jobs against the DB and classify each into a bucket.

    Args:
        incoming:         Jobs fetched from all sources this run.
        existing:         {unique_key: content_hash} for all active DB jobs.
        existing_sources: {unique_key: source} for all active DB jobs.
                          When provided together with active_sources, enables
                          per-source expiry logic (see below).
        active_sources:   Set of source names that returned at least one job
                          this run.  A job whose source is NOT in this set is
                          left untouched — its last_seen_at stays unchanged so
                          the grace period in mark_expired handles eventual
                          cleanup if the source stays broken long enough.
                          Pass None (default) to use the old behaviour where
                          every missing key becomes an expiry candidate.

    Returns:
        DiffResult with four buckets: new, updated, expired, skipped.
    """
    result = DiffResult()
    incoming_keys = set()
    use_source_filter = existing_sources is not None and active_sources is not None

    for job in incoming:
        key  = job.unique_key
        hash = job.content_hash()
        incoming_keys.add(key)

        if key not in existing:
            result.new.append(job)
            logger.debug("NEW     %s — %s @ %s", key, job.title, job.company)

        elif existing[key] != hash:
            result.updated.append(job)
            logger.debug("UPDATED %s — hash %s→%s", key, existing[key][:8], hash[:8])

        else:
            result.skipped.append(key)
            logger.debug("SKIP    %s", key)

    # Jobs in DB but absent from this fetch
    for key in existing:
        if key not in incoming_keys:
            if use_source_filter:
                job_source = existing_sources.get(key)
                if job_source not in active_sources:
                    # Source failed this run — leave untouched.
                    # last_seen_at won't be bumped, so grace period in
                    # mark_expired will expire it if the source stays
                    # broken beyond grace_days.
                    logger.debug("HELD    %s — source %s did not run", key, job_source)
                    continue
            result.expired.append(key)
            logger.debug("EXPIRED %s", key)

    logger.info("Diff: %s", result.summary())
    return result
