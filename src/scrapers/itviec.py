"""
scrapers/itviec.py — ITViec scraper with correct selectors confirmed via DevTools.

Confirmed selectors:
  - Job titles: h3[data-controller="utm-tracking"]
  - Job URL:    data-url attribute (not href)
  - 20 jobs per page, all pre-rendered (no scrolling needed)

SETUP (run once):
    pip install playwright playwright-stealth
    playwright install chromium

USAGE:
    python -m src.scrapers.itviec --show
    python -m src.scrapers.itviec
    from src.scrapers.itviec import fetch_itviec
"""

import asyncio
import re
import hashlib
import sys
from datetime import date
from typing import Optional

from src.classifier import classify
from src.models import JobPosting

SEARCH_QUERIES = [
    "data engineer",
    "data scientist",
    "project manager",
    "scrum master",
    "delivery manager",
]

LOCATION = "ho-chi-minh-hcm"
BASE_URL  = "https://itviec.com"
MAX_PAGES = 3


async def _scrape_itviec(headless: bool = True) -> list[JobPosting]:
    from playwright.async_api import async_playwright
    try:
        from playwright_stealth import Stealth
        HAS_STEALTH = True
    except ImportError:
        HAS_STEALTH = False

    postings: dict[str, JobPosting] = {}
    today = date.today()

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--window-size=1280,900",
            ],
        )

        for query in SEARCH_QUERIES:
            print(f"  Searching ITViec: '{query}'...")
            slug = query.replace(" ", "-")

            # Fresh context per query — prevents Cloudflare tracking across queries
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                locale="vi-VN",
                viewport={"width": 1280, "height": 900},
                extra_http_headers={"Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8"},
            )

            # Stealth must be applied to context BEFORE any pages are created
            if HAS_STEALTH:
                await Stealth().apply_stealth_async(context)

            for page_num in range(1, MAX_PAGES + 1):
                url = f"{BASE_URL}/it-jobs/{slug}/{LOCATION}" + (
                    f"?page={page_num}" if page_num > 1 else ""
                )

                page = await context.new_page()

                try:
                    await page.goto(url, timeout=45_000, wait_until="domcontentloaded")
                    await asyncio.sleep(5)

                    # Check for Cloudflare
                    body = await page.inner_text("body")
                    if "just a moment" in body.lower():
                        print(f"    Cloudflare challenge, waiting...")
                        await asyncio.sleep(8)

                    # Wait for job cards
                    try:
                        await page.wait_for_selector(
                            "h3[data-controller='utm-tracking']",
                            timeout=15_000
                        )
                    except Exception:
                        print(f"    No jobs found on page {page_num}, stopping.")
                        await page.close()
                        break

                    jobs = await _parse_page(page, today)
                    print(f"    Page {page_num}: found {len(jobs)} relevant jobs")

                    if not jobs:
                        await page.close()
                        break

                    for job in jobs:
                        postings.setdefault(job.unique_key, job)

                except Exception as e:
                    print(f"    Warning — '{query}' page {page_num}: {e}")
                finally:
                    try:
                        await page.close()
                    except Exception:
                        pass

                await asyncio.sleep(2)

            await context.close()  # Close context after each query
            await asyncio.sleep(3)  # Polite delay between queries

        await browser.close()

    return list(postings.values())


async def _parse_page(page, today: date) -> list[JobPosting]:
    results = []
    seen = set()

    cards = await page.query_selector_all("h3[data-controller='utm-tracking']")
    print(f"    Raw cards found: {len(cards)}")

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
    title = (await card.inner_text()).strip()
    if not title or len(title) < 4:
        return None

    tags = classify(title)
    if not tags:
        return None

    data_url = await card.get_attribute("data-url") or ""
    clean_url = data_url.split("?")[0]
    if not clean_url:
        return None
    url = clean_url if clean_url.startswith("http") else f"https://itviec.com{clean_url}"

    match = re.search(r"-(\d+)$", clean_url)
    external_id = match.group(1) if match else hashlib.md5(url.encode()).hexdigest()[:12]

    company = "Unknown"
    try:
        company = await card.evaluate("""el => {
            // h3 is the card — company span is a sibling, not a child.
            // Walk up until we find an ancestor that has BOTH this h3 AND span.ims-2.
            // Do NOT stop early just because h3s.length===1 — that may be a title-only wrapper.
            let node = el;
            for (let i = 0; i < 12; i++) {
                const parent = node.parentElement;
                if (!parent) break;
                node = parent;
                // Only query span once we see a companies link nearby (avoid top-level early hits)
                const span = node.querySelector('span.ims-2');
                if (!span) continue;
                // Verify this ancestor contains exactly our one h3 (= single card)
                const h3s = node.querySelectorAll("h3[data-controller='utm-tracking']");
                if (h3s.length === 1) {
                    const name = span.innerText.trim();
                    if (name.length > 1) return name;
                }
                if (h3s.length > 1) break;  // overshot — multiple cards, stop
            }
            // Fallback: img alt text
            node = el;
            for (let i = 0; i < 12; i++) {
                const parent = node.parentElement;
                if (!parent) break;
                node = parent;
                const img = node.querySelector('img[alt*="Logo"], img[alt*="logo"]');
                if (img && img.alt) {
                    let name = img.alt
                        .replace(/\s*(Vietnam|Vi\u1ec7t Nam)?\s*Small Logo$/i, '')
                        .replace(/\s*Logo$/i, '')
                        .trim();
                    if (name.length > 1) return name;
                }
                const h3s = node.querySelectorAll("h3[data-controller='utm-tracking']");
                if (h3s.length > 1) break;
            }
            return 'Unknown';
        }""")
    except Exception:
        pass

    salary_text = None
    try:
        raw_salary = await card.evaluate("""el => {
            let node = el;
            for (let i = 0; i < 8; i++) {
                node = node.parentElement;
                if (!node) break;
                const s = node.querySelector('.salary, [class*="salary"]');
                if (s) return s.innerText.trim();
            }
            return null;
        }""")
        if raw_salary and "sign in" not in raw_salary.lower() and "love" not in raw_salary.lower():
            salary_text = raw_salary
    except Exception:
        pass

    # ITViec cards have two separate fields — confirmed via DevTools 2026-05-19:
    #   work type : .text-rich-grey.flex-shrink-0       → "Remote" | "Hybrid" | "At office"
    #   city      : .text-rich-grey.text-truncate.text-nowrap → "Ho Chi Minh" etc.
    # The old selector (.location / [class*="location"]) matched nothing — silent fallback.
    location  = "Hồ Chí Minh"
    is_remote = False
    try:
        loc_data = await card.evaluate("""el => {
            let node = el;
            for (let i = 0; i < 8; i++) {
                node = node.parentElement;
                if (!node) break;
                const workType = node.querySelector('.text-rich-grey.flex-shrink-0');
                const city     = node.querySelector('.text-rich-grey.text-truncate.text-nowrap');
                if (workType || city) {
                    return {
                        workType: workType ? workType.innerText.trim() : null,
                        city:     city     ? city.innerText.trim()     : null,
                    };
                }
            }
            return null;
        }""")
        if loc_data:
            if loc_data.get("city"):
                location = loc_data["city"]
            work_type = (loc_data.get("workType") or "").strip()
            is_remote = work_type.lower() == "remote"
    except Exception:
        pass

    return JobPosting(
        source="itviec",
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


def fetch_itviec(headless: bool = True) -> list[JobPosting]:
    return asyncio.run(_scrape_itviec(headless=headless))


if __name__ == "__main__":
    show = "--show" in sys.argv
    print("Testing ITViec scraper...")
    jobs = fetch_itviec(headless=not show)
    print(f"\nTotal relevant jobs: {len(jobs)}")
    for j in jobs[:15]:
        tags_str = " + ".join(t.value for t in j.tags)
        print(f"  {j.title}")
        print(f"    Company : {j.company}")
        print(f"    Salary  : {j.salary_text or 'N/A'}")
        print(f"    Tags    : {tags_str}")
        print(f"    URL     : {j.url}")
        print()
