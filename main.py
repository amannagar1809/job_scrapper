from pathlib import Path
import re
from urllib.parse import urlencode

from playwright.sync_api import Locator, Page, sync_playwright

AUTH_STATE_PATH = Path(__file__).with_name("auth.json")
SEARCH_URL = "https://www.linkedin.com/search/results/content/"
FEED_CONTAINER_SELECTOR = "div.scaffold-finite-scroll__content"
EXPAND_CONTROL_NAME = re.compile(r"^\s*(?:…\s*)?(?:see\s+)?more\s*$", re.IGNORECASE)


def expand_post(post: Locator) -> bool:
    """Click a post's exact 'See more' or 'More' control when present."""
    for role in ("button", "link"):
        controls = post.get_by_role(role, name=EXPAND_CONTROL_NAME)
        for index in range(controls.count()):
            control = controls.nth(index)
            if control.is_visible() and control.is_enabled():
                control.click()
                return True
    return False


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


def main() -> None:
    if not AUTH_STATE_PATH.is_file():
        raise SystemExit("No auth.json found. Run `python auth.py` to log in first.")

    job_role = input("Enter a job role to search: ").strip()
    if not job_role:
        raise SystemExit("A job role is required.")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            context = browser.new_context(storage_state=str(AUTH_STATE_PATH))
            page = context.new_page()
            open_filtered_search(page, job_role)
            print("Filtered LinkedIn results are open in Chromium.")
            input("Press Enter to close the browser...")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
