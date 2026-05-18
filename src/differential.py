"""
differential.py — Compares fetched jobs against the DB to detect new, updated, and expired.

Three states:
  NEW     — key does not exist in DB yet
  UPDATED — key exists but content_hash changed (title or salary edited)
  EXPIRED — key was in DB but did not appear in this fetch

EXPIRED is what makes this different from a simple price tracker:
  A stock price always exists — only the value changes.
  A job posting can disappear — we need to detect and mark it.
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
    existing: dict[str, str],   # {unique_key: content_hash} from DB
) -> DiffResult:
    """
    Compare incoming jobs against existing and classify each one.

    Args:
        incoming:  List of jobs just fetched from all sources.
        existing:  Dict {unique_key: content_hash} from DB (active jobs only).

    Returns:
        DiffResult with four buckets: new, updated, expired, skipped.
    """
    result = DiffResult()
    incoming_keys = set()

    for job in incoming:
        key  = job.unique_key
        hash = job.content_hash()
        incoming_keys.add(key)

        if key not in existing:
            result.new.append(job)
            logger.debug("NEW     %s -- %s @ %s", key, job.title, job.company)

        elif existing[key] != hash:
            result.updated.append(job)
            logger.debug("UPDATED %s -- hash %s->%s", key, existing[key][:8], hash[:8])

        else:
            result.skipped.append(key)
            logger.debug("SKIP    %s", key)

    # Jobs in DB that did not appear in this fetch -> mark expired
    for key in existing:
        if key not in incoming_keys:
            result.expired.append(key)
            logger.debug("EXPIRED %s", key)

    logger.info("Diff: %s", result.summary())
    return result
