"""
config.py — Single place to configure VN Job Pulse.

Edit this file to change what jobs you track and which cities to search.
Everything else (scrapers, classifier, pipeline) reads from here automatically.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  QUICK START — change keywords and city, done:

    SEARCH_KEYWORDS = ["sales manager", "sales executive"]
    CITIES = [HANOI]    <- swap HO_CHI_MINH for HANOI or DA_NANG
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

# ── 1. WHAT TO SEARCH FOR ─────────────────────────────────────────────────────
#
# Plain English keywords. Spaces are fine — scrapers auto-convert to the
# hyphen/slug format each site requires.

SEARCH_KEYWORDS = [
    "data_engineer",
    "data scientist",
    "project manager",
    "scrum master",
    "delivery manager",
]


# ── 2. HOW TO CLASSIFY RESULTS ────────────────────────────────────────────────
#
# Maps a tag name (stored in DB) → list of title patterns that trigger it.
# If a fetched job title matches none of these, it is silently dropped.
#
# To add a new role (e.g. sales):
#   "sales_manager": ["sales manager", "sales executive", "sales lead", "bd manager"],
#
# ⚠️  Tag names must be lowercase with underscores.
# ⚠️  If you remove a tag that already exists in the DB, old rows keep the
#     old tag string — the DB won't break, but the pipeline won't re-tag them.

ROLES = {
    "data_engineer": [
        "data engineer", "data engineering", "etl developer",
        "pipeline engineer", "data pipeline", "analytics engineer",
        "data architect", "data scientist", "data analyst",
        "etl specialist", "data manager", "mlops", "ml engineer",
        "machine learning engineer", "ai engineer", "big data",
        "data platform", "data infrastructure",
    ],
    "project_manager": [
        "project manager", "project lead", "pm ", " pm,", "(pm)",
        "technical pm", "it project", "program manager",
        "product manager", "product owner", "it manager",
    ],
    "scrum_master": [
        "scrum master", "scrum lead", "agile master", "agile coach",
        "agile lead", "kanban",
    ],
    "delivery_manager": [
        "delivery manager", "delivery lead", "delivery leader",
        "service delivery", "engagement manager",
    ],
    "python_required": [
        "python", "django", "fastapi", "flask",
    ],
}


# ── 3. WHERE TO SEARCH ────────────────────────────────────────────────────────
#
# Each city entry tells each scraper how to filter for that city.
# Use the pre-built constants below, or build your own.
#
# To search multiple cities:
#   CITIES = [HO_CHI_MINH, HANOI]
#
# To search all Vietnam (no city filter):
#   CITIES = [ALL_VIETNAM]
#
# ⚠️  Always verify city slugs by searching on the site and copying the URL.
#     HCM is confirmed. Hanoi and Da Nang are confirmed for TopCV, CareerViet

HO_CHI_MINH = {
    "name": "Ho Chi Minh",
    # ITViec: itviec.com/it-jobs/{keyword}/ho-chi-minh-hcm
    "itviec_slug": "ho-chi-minh-hcm",                    # confirmed ✅
    # VietnamWorks: filter by cityName in API response
    "vietnamworks_keywords": ["chi minh", "hcm", "ho chi minh"],
    # TopCV: topcv.vn/tim-viec-lam-{kw}-tai-ho-chi-minh-kl2?...&locations=l2
    "topcv_slug":  "tai-ho-chi-minh-kl2",                # confirmed ✅
    "topcv_param": "l2",                                  # confirmed ✅
    # CareerViet: careerviet.vn/viec-lam/{kw}-tai-ho-chi-minh-kl8-vi.html
    "careerviet_code":  "kl8",                            # confirmed ✅
    "careerviet_label": "ho-chi-minh",
}

HANOI = {
    "name": "Hanoi",
    "itviec_slug": "ha-noi",                              # ⚠️ assumed — verify from ITViec URL
    "vietnamworks_keywords": ["ha noi", "hanoi"],
    "topcv_slug":  "tai-ha-noi-kl1",                     # confirmed ✅
    "topcv_param": "l1",                                  # confirmed ✅
    "careerviet_code":  "kl1",                            # confirmed ✅
    "careerviet_label": "ha-noi",
}

DA_NANG = {
    "name": "Da Nang",
    "itviec_slug": "da-nang",                             # ⚠️ assumed — verify from ITViec URL
    "vietnamworks_keywords": ["da nang", "danang"],
    "topcv_slug":  "tai-da-nang-kl8",                    # confirmed ✅
    "topcv_param": "l8",                                  # confirmed ✅
    "careerviet_code":  "kl8",                            # confirmed ✅
    "careerviet_label": "da-nang",
}

ALL_VIETNAM = {
    "name": "All Vietnam",
    "itviec_slug": None,              # None = no city filter in URL
    "vietnamworks_keywords": [],      # empty = accept all cities
    "topcv_slug":  None,
    "topcv_param": None,
    "careerviet_code":  None,
    "careerviet_label": None,
}

# Active city list — edit this line to change where you search
CITIES = [HO_CHI_MINH]