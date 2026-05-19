"""
scrapers/careerviet.py — CareerViet scraper using requests + BeautifulSoup.

No browser needed — plain HTML, no Cloudflare.

Confirmed selectors (DevTools 2026-05-15):
  - Card:    .job-item
  - Title:   a.job_link
  - Job ID:  hex in URL e.g. 35C750D8
  - Company: a.company-name
  - Salary:  [class*="salary"] -> strip "Luong:" prefix
  - Location:[class*="location"] or [class*="city"]

City codes confirmed:
  - HCM:     kl8  (tai-ho-chi-minh-kl8)
  - Hanoi:   kl5  (assumed — verify from CareerViet URL)
  - Da Nang: kl3  (assumed — verify from CareerViet URL)

USAGE:
    python -m src.scrapers.careerviet
    from src.scrapers.careerviet import fetch_careerviet
"""

import re
import hashlib
import sys
import time
from datetime import date
from typing import Optional

import requests
from bs4 import BeautifulSoup

from config import SEARCH_KEYWORDS, CITIES
from src.classifier import classify
from src.models import JobPosting

BASE_URL  = "https://careerviet.vn"
MAX_PAGES = 3

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def _fetch_page(query_slug: str, city: dict, page: int = 1) -> Optional[BeautifulSoup]:
    code  = city["careerviet_code"]
    label = city["careerviet_label"]

    if code and label:
        url = f"{BASE_URL}/viec-lam/{query_slug}-tai-{label}-{code}-vi.html"
    else:
        url = f"{BASE_URL}/viec-lam/{query_slug}-vi.html"

    if page > 1:
        url += f"?page={page}"

    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "html.parser")
    except Exception as e:
        print(f"    Error fetching {url}: {e}")
        return None


def _parse_card(card, today: date) -> Optional[JobPosting]:
    title_el = card.select_one("a.job_link")
    if not title_el:
        return None

    title = title_el.get_text(strip=True)
    if not title:
        return None

    tags = classify(title)
    if not tags:
        return None

    url = title_el.get("href", "")
    if url and not url.startswith("http"):
        url = f"https://careerviet.vn{url}"

    id_match    = re.search(r"\.([0-9A-F]{8})\.html", url, re.IGNORECASE)
    external_id = id_match.group(1) if id_match else hashlib.md5(url.encode()).hexdigest()[:8]

    company = "Unknown"
    company_el = card.select_one("a.company-name")
    if company_el:
        company = company_el.get_text(strip=True)

    salary_text = None
    salary_el   = card.select_one("[class*='salary']")
    if salary_el:
        raw = salary_el.get_text(strip=True)
        raw = re.sub(r"^Luong\s*:\s*", "", raw, flags=re.IGNORECASE).strip()
        if raw and raw.lower() not in ("canh tranh", "thoa thuan", ""):
            salary_text = raw

    location  = "Ho Chi Minh"
    is_remote = False
    loc_el    = card.select_one("[class*='location']") or card.select_one("[class*='city']")
    if loc_el:
        loc = loc_el.get_text(strip=True)
        if loc:
            location  = loc
            is_remote = "remote" in loc.lower() or "remote" in title.lower()

    return JobPosting(
        source="careerviet",
        external_id=external_id,
        title=title,
        company=company,
        location=location,
        url=url,
        tags=tags,
        posted_date=today,
        salary_text=salary_text,
        is_remote=is_remote,
    )


def fetch_careerviet() -> list[JobPosting]:
    today    = date.today()
    postings: dict[str, JobPosting] = {}

    for city in CITIES:
        for query in SEARCH_KEYWORDS:
            slug = query.replace(" ", "-")
            print(f"  CareerViet [{city['name']}]: '{query}'...")

            for page_num in range(1, MAX_PAGES + 1):
                soup = _fetch_page(slug, city, page_num)
                if not soup:
                    break

                cards = soup.select(".job-item")
                print(f"    Page {page_num}: {len(cards)} cards")
                if not cards:
                    break

                count = 0
                for card in cards:
                    posting = _parse_card(card, today)
                    if posting and posting.unique_key not in postings:
                        postings[posting.unique_key] = posting
                        count += 1

                print(f"    Page {page_num}: {count} relevant jobs added")

                next_el = soup.select_one("a[rel='next'], .pagination .next a")
                if not next_el:
                    break

                time.sleep(1)

    print(f"  CareerViet total: {len(postings)} relevant jobs")
    return list(postings.values())


if __name__ == "__main__":
    print("Testing CareerViet scraper...")
    jobs = fetch_careerviet()
    print(f"\nTotal: {len(jobs)} relevant jobs")
    for j in jobs[:15]:
        print(f"  {j.title}")
        print(f"    Company : {j.company}")
        print(f"    Salary  : {j.salary_text or 'N/A'}")
        print(f"    Tags    : {', '.join(j.tags)}")
        print(f"    URL     : {j.url}")
        print()
