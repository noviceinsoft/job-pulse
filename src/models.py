"""
models.py — Shared data structures.

JobPosting is the single normalized format every scraper must produce.
tags is a list of strings matching keys defined in config.ROLES.
"""
import hashlib
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Optional


class JobStatus(str, Enum):
    ACTIVE  = "active"
    EXPIRED = "expired"


@dataclass
class JobPosting:
    source:      str           # "itviec" | "vietnamworks" | "topcv" | "careerviet"
    external_id: str           # ID from the source site (used for deduplication)
    title:       str
    company:     str
    location:    str
    url:         str
    tags:        list[str]     # e.g. ["data_engineer", "python_required"]
    posted_date: Optional[date] = None
    salary_text: Optional[str] = None
    is_remote:   bool = False

    def content_hash(self) -> str:
        """
        SHA-256 of fields that can change over time.
        If title or salary changes -> different hash -> triggers update.
        """
        raw = "|".join([
            self.title.lower().strip(),
            self.company.lower().strip(),
            self.salary_text or "",
            ",".join(sorted(self.tags)),
            str(self.is_remote),
        ])
        return hashlib.sha256(raw.encode()).hexdigest()

    @property
    def unique_key(self) -> str:
        """Primary key in DB: source::external_id."""
        return f"{self.source}::{self.external_id}"
