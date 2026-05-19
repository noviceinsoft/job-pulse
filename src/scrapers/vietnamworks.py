"""
scrapers/vietnamworks.py — VietnamWorks scraper via REST API.

Endpoint: POST https://ms.vietnamworks.com/job-search/v1.0/search
No authentication, no browser needed. Confirmed live 2026-05-15.

USAGE:
    python -m src.scrapers.vietnamworks
    from src.scrapers.vietnamworks import fetch_vietnamworks
"""

import sys
import time
import requests
from datetime import date, datetime
from typing import Optional

from config import SEARCH_KEYWORDS, CITIES
from src.classifier import classify
from src.models import JobPosting

API_URL       = "https://ms.vietnamworks.com/job-search/v1.0/search"
JOBS_PER_PAGE = 50
MAX_PAGES     = 4

HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Origin":  "https://www.vietnamworks.com",
    "Referer": "https://www.vietnamworks.com/",
}


def _search(query: str, page: int = 0) -> dict:
    payload = {"query": query, "hitsPerPage": JOBS_PER_PAGE, "page": page}
    resp = requests.post(API_URL, headers=HEADERS, json=payload, timeout=15)
    resp.raise_for_status()
    return resp.json()


def _parse_job(job: dict, today: date, city_keywords: list[str]) -> Optional[JobPosting]:
    title = (job.get("jobTitle") or "").strip()
    if not title:
        return None

    tags = classify(title)
    if not tags:
        return None

    url = job.get("jobUrl") or ""
    if url and not url.startswith("http"):
        url = f"https://www.vietnamworks.com{url}"

    external_id = str(job.get("jobId") or "")
    if not external_id:
        return None

    company = (job.get("companyName") or "Unknown").strip()

    salary_text = None
    sal_min  = job.get("salaryMin") or 0
    sal_max  = job.get("salaryMax") or 0
    currency = job.get("salaryCurrency") or "VND"
    pretty   = (job.get("prettySalary") or "").strip()

    if sal_min > 0 or sal_max > 0:
        if sal_min and sal_max:
            salary_text = f"{sal_min:,}-{sal_max:,} {currency}"
        elif sal_max:
            salary_text = f"Up to {sal_max:,} {currency}"
    elif pretty and pretty.lower() not in ("thuong luong", ""):
        salary_text = pretty

    locations  = job.get("workingLocations") or []
    city_names = [(loc.get("cityName") or "").strip() for loc in locations]

    # Filter by city if keywords are set (empty list = all Vietnam)
    if city_keywords:
        in_city = any(
            any(kw in city.lower() for kw in city_keywords)
            for city in city_names
        )
        if not in_city and city_names:
            return None

    location  = city_names[0] if city_names else "Vietnam"
    is_remote = any("remote" in city.lower() for city in city_names) or "remote" in title.lower()

    posted_date = today
    approved_on = job.get("approvedOn") or ""
    if approved_on:
        try:
            posted_date = datetime.fromisoformat(approved_on[:10]).date()
        except Exception:
            pass

    return JobPosting(
        source="vietnamworks",
        external_id=external_id,
        title=title,
        company=company,
        location=location,
        url=url,
        tags=tags,
        posted_date=posted_date,
        salary_text=salary_text,
        is_remote=is_remote,
    )


def fetch_vietnamworks() -> list[JobPosting]:
    today    = date.today()
    postings: dict[str, JobPosting] = {}

    for city in CITIES:
        city_keywords = city["vietnamworks_keywords"]

        for query in SEARCH_KEYWORDS:
            print(f"  VietnamWorks [{city['name']}]: '{query}'...")
            try:
                for page_num in range(MAX_PAGES):
                    result   = _search(query, page=page_num)
                    meta     = result.get("meta", {})
                    jobs     = result.get("data", [])
                    nb_pages = meta.get("nbPages", 1)
                    nb_hits  = meta.get("nbHits", 0)

                    print(f"    Page {page_num + 1}/{min(MAX_PAGES, nb_pages)}: "
                          f"{len(jobs)} jobs (total: {nb_hits})")

                    for job in jobs:
                        posting = _parse_job(job, today, city_keywords)
                        if posting:
                            postings.setdefault(posting.unique_key, posting)

                    if page_num + 1 >= min(MAX_PAGES, nb_pages):
                        break

                    time.sleep(0.5)

            except Exception as e:
                print(f"    VietnamWorks error for '{query}': {e}")

    print(f"  VietnamWorks total: {len(postings)} relevant jobs")
    return list(postings.values())


if __name__ == "__main__":
    print("Testing VietnamWorks scraper...")
    jobs = fetch_vietnamworks()
    print(f"\nTotal: {len(jobs)} relevant jobs")
    for j in jobs[:15]:
        print(f"  {j.title}")
        print(f"    Company : {j.company}")
        print(f"    Salary  : {j.salary_text or 'N/A'}")
        print(f"    Location: {j.location}")
        print(f"    Tags    : {', '.join(j.tags)}")
        print(f"    URL     : {j.url}")
        print()
