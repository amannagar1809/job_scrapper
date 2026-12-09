from urllib.parse import urlencode

from playwright.sync_api import Page

SEARCH_URL = "https://www.linkedin.com/search/results/content/"
FEED_CONTAINER_SELECTOR = "div.scaffold-finite-scroll__content"


def open_filtered_search(page: Page, job_role: str) -> None:
    """Open LinkedIn post results for a role, sorted by relevance from the past day."""
    if not job_role.strip():
        raise ValueError("job_role must not be empty")

    query = urlencode(
        {
            "keywords": job_role.strip(),
            "datePosted": '"past-24h"',
            "sortBy": '"relevance"',
        }
    )
    page.goto(f"{SEARCH_URL}?{query}", wait_until="domcontentloaded")
    page.locator(FEED_CONTAINER_SELECTOR).wait_for(state="visible", timeout=30_000)
    page.wait_for_timeout(4_000)
