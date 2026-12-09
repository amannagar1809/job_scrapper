from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

AUTH_STATE_PATH = Path(__file__).with_name("auth.json")


def main() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.goto("https://www.linkedin.com", wait_until="domcontentloaded")

            try:
                page.wait_for_url("**/feed/**", timeout=120_000)
            except PlaywrightTimeoutError:
                raise SystemExit(
                    "LinkedIn feed was not reached within 120 seconds; "
                    "session state was not saved."
                ) from None

            context.storage_state(path=str(AUTH_STATE_PATH))
            print(f"LinkedIn session state saved to {AUTH_STATE_PATH.name}.")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
