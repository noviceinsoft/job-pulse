"""
scrapers/itviec.py — ITViec scraper using Playwright + stealth.

Confirmed selectors (DevTools 2026-05-15):
  - Title:   h3[data-controller="utm-tracking"] — NOT <a>, NOT <h2>
  - URL:     data-url attribute on h3 — NOT href
  - Company: img[alt*="Logo"] -> strip " Vietnam Small Logo" from alt text
  - 20 jobs pre-rendered per page — no scrolling needed
  - Pagination: ?page=2, ?page=3

SETUP (run once):
    pip install playwright playwright-stealth
    playwright install chromium

USAGE:
    python -m src.scrapers.itviec --show
    from src.scrapers.itviec import fetch_itviec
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

        for city in CITIES:
            city_slug = city["itviec_slug"]

            for query in SEARCH_KEYWORDS:
                slug = query.replace(" ", "-")
                print(f"  ITViec [{city['name']}]: '{query}'...")

                # Fresh context per query — prevents Cloudflare tracking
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
                if HAS_STEALTH:
                    await Stealth().apply_stealth_async(context)

                for page_num in range(1, MAX_PAGES + 1):
                    if city_slug:
                        url = f"{BASE_URL}/it-jobs/{slug}/{city_slug}"
                    else:
                        url = f"{BASE_URL}/it-jobs/{slug}"
                    if page_num > 1:
                        url += f"?page={page_num}"

                    page = await context.new_page()
                    try:
                        await page.goto(url, timeout=45_000, wait_until="domcontentloaded")
                        await asyncio.sleep(5)

                        body = await page.inner_text("body")
                        if "just a moment" in body.lower():
                            await asyncio.sleep(8)

                        try:
                            await page.wait_for_selector(
                                "h3[data-controller='utm-tracking']",
                                timeout=15_000
                            )
                        except Exception:
                            print(f"    No jobs on page {page_num}, stopping.")
                            await page.close()
                            break

                        jobs = await _parse_page(page, today)
                        print(f"    Page {page_num}: {len(jobs)} relevant jobs")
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

                await context.close()
                await asyncio.sleep(3)

        await browser.close()

    return list(postings.values())


async def _parse_page(page, today: date) -> list[JobPosting]:
    results = []
    seen = set()
    cards = await page.query_selector_all("h3[data-controller='utm-tracking']")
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
            let node = el;
            for (let i = 0; i < 12; i++) {
                const parent = node.parentElement;
                if (!parent) break;
                node = parent;
                const span = node.querySelector('span.ims-2');
                if (!span) continue;
                const h3s = node.querySelectorAll("h3[data-controller='utm-tracking']");
                if (h3s.length === 1) {
                    const name = span.innerText.trim();
                    if (name.length > 1) return name;
                }
                if (h3s.length > 1) break;
            }
            node = el;
            for (let i = 0; i < 12; i++) {
                const parent = node.parentElement;
                if (!parent) break;
                node = parent;
                const img = node.querySelector('img[alt*="Logo"], img[alt*="logo"]');
                if (img && img.alt) {
                    let name = img.alt
                        .replace(/\\s*(Vietnam|Vi\\u1ec7t Nam)?\\s*Small Logo$/i, '')
                        .replace(/\\s*Logo$/i, '')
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
        raw = await card.evaluate("""el => {
            let node = el;
            for (let i = 0; i < 8; i++) {
                node = node.parentElement;
                if (!node) break;
                const s = node.querySelector('.salary, [class*="salary"]');
                if (s) return s.innerText.trim();
            }
            return null;
        }""")
        if raw and "sign in" not in raw.lower() and "love" not in raw.lower():
            salary_text = raw
    except Exception:
        pass

    location  = "Ho Chi Minh"
    is_remote = False
    try:
        loc = await card.evaluate("""el => {
            let node = el;
            for (let i = 0; i < 8; i++) {
                node = node.parentElement;
                if (!node) break;
                const l = node.querySelector('.location, [class*="location"]');
                if (l) return l.innerText.trim();
            }
            return null;
        }""")
        if loc:
            location  = loc
            is_remote = "remote" in loc.lower()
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
    print(f"\nTotal: {len(jobs)} relevant jobs")
    for j in jobs[:15]:
        print(f"  {j.title}")
        print(f"    Company : {j.company}")
        print(f"    Salary  : {j.salary_text or 'N/A'}")
        print(f"    Tags    : {', '.join(j.tags)}")
        print(f"    URL     : {j.url}")
        print()
