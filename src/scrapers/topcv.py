"""
scrapers/topcv.py — TopCV scraper using Playwright + stealth.

Confirmed selectors (DevTools 2026-05-15):
  - Card:    .job-item-search-result
  - Job ID:  data-job-id attribute
  - Title:   h3.title a
  - Company: a[href*="/cong-ty/"]
  - Salary:  [class*="salary"] -> first line only
  - 50 jobs per page, no pagination needed

City slugs confirmed:
  - HCM:     tai-ho-chi-minh-kl2 / l2
  - Hanoi:   tai-ha-noi-kl1 / l1
  - Da Nang: tai-da-nang-kl8 / l8

SETUP (run once):
    pip install playwright playwright-stealth
    playwright install chromium

USAGE:
    python -m src.scrapers.topcv --show
    from src.scrapers.topcv import fetch_topcv
"""

import asyncio
import re
import hashlib
import sys
from datetime import date
from typing import Optional

from config import SEARCH_KEYWORDS, CITIES
from src.classifier import classify
from src.models import JobPosting

BASE_URL = "https://www.topcv.vn"


async def _scrape_topcv(headless: bool = True) -> list[JobPosting]:
    from playwright.async_api import async_playwright
    try:
        from playwright_stealth import Stealth
        HAS_STEALTH = True
    except ImportError:
        HAS_STEALTH = False
        print("  Warning: playwright-stealth not installed.")

    postings: dict[str, JobPosting] = {}
    today = date.today()

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )

        for city in CITIES:
            loc_slug  = city["topcv_slug"]
            loc_param = city["topcv_param"]

            for query in SEARCH_KEYWORDS:
                slug = query.replace(" ", "-")
                print(f"  TopCV [{city['name']}]: '{query}'...")

                if loc_slug:
                    url = f"{BASE_URL}/tim-viec-lam-{slug}-{loc_slug}?type_keyword=1&sba=1&locations={loc_param}"
                else:
                    url = f"{BASE_URL}/tim-viec-lam-{slug}?type_keyword=1&sba=1"

                context = await browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    ),
                    locale="vi-VN",
                    viewport={"width": 1280, "height": 900},
                )
                if HAS_STEALTH:
                    await Stealth().apply_stealth_async(context)
                page = await context.new_page()

                try:
                    await page.goto(url, timeout=40_000, wait_until="domcontentloaded")
                    try:
                        await page.wait_for_selector(".job-item-search-result", timeout=15_000)
                    except Exception:
                        print(f"    No jobs found for '{query}'")
                        await page.close()
                        await context.close()
                        continue

                    await asyncio.sleep(2)
                    jobs = await _parse_page(page, today)
                    print(f"    Found {len(jobs)} relevant jobs")
                    for job in jobs:
                        postings.setdefault(job.unique_key, job)

                except Exception as e:
                    print(f"    Warning — '{query}': {e}")
                finally:
                    try:
                        await page.close()
                        await context.close()
                    except Exception:
                        pass

                await asyncio.sleep(2)

        await browser.close()

    return list(postings.values())


async def _parse_page(page, today: date) -> list[JobPosting]:
    results = []
    seen    = set()
    cards   = await page.query_selector_all(".job-item-search-result")
    print(f"    Raw cards: {len(cards)}")
    for card in cards:
        try:
            posting = await _parse_card(card, today)
            if posting and posting.external_id not in seen:
                results.append(posting)
                seen.add(posting.external_id)
        except Exception:
            continue
    return results


async def _parse_card(card, today: date) -> Optional[JobPosting]:
    external_id = await card.get_attribute("data-job-id") or ""
    if not external_id:
        return None

    title_el = await card.query_selector("h3.title a")
    if not title_el:
        return None

    title = (await title_el.inner_text()).strip()
    if not title:
        return None

    tags = classify(title)
    if not tags:
        return None

    href = await title_el.get_attribute("href") or ""
    if href and not href.startswith("http"):
        href = f"https://www.topcv.vn{href}"
    if external_id not in href:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]
        url  = f"https://www.topcv.vn/viec-lam/{slug}-{external_id}.html"
    else:
        url = href

    company = "Unknown"
    company_el = await card.query_selector("a[href*='/cong-ty/']")
    if company_el:
        company = (await company_el.inner_text()).strip()

    salary_text = None
    salary_el   = await card.query_selector("[class*='salary']")
    if salary_el:
        raw = (await salary_el.inner_text()).strip()
        salary_line = raw.split("\n")[0].strip()
        if salary_line and salary_line.lower() not in ("thoa thuan", ""):
            salary_text = salary_line

    location  = "Ho Chi Minh"
    is_remote = False
    loc_el    = await card.query_selector(".box-smart-item, [class*='location'], [class*='city'], [class*='address']")
    if loc_el:
        loc = (await loc_el.inner_text()).strip()
        if loc:
            location  = loc
            is_remote = "remote" in loc.lower() or "remote" in title.lower()

    return JobPosting(
        source="topcv",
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


def fetch_topcv(headless: bool = True) -> list[JobPosting]:
    return asyncio.run(_scrape_topcv(headless=headless))


if __name__ == "__main__":
    show = "--show" in sys.argv
    print("Testing TopCV scraper...")
    jobs = fetch_topcv(headless=not show)
    print(f"\nTotal: {len(jobs)} relevant jobs")
    for j in jobs[:15]:
        print(f"  {j.title}")
        print(f"    Company : {j.company}")
        print(f"    Salary  : {j.salary_text or 'N/A'}")
        print(f"    Tags    : {', '.join(j.tags)}")
        print(f"    URL     : {j.url}")
        print()
