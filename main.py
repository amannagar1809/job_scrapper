import time
import random
import urllib.parse
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright

import database
import extractor


def open_filtered_search(page, job_role: str):
    encoded_role = urllib.parse.quote(job_role)
    domain = "https://www.linkedin.com"
    path = "/search/results/content/"
    params = f"?keywords={encoded_role}&datePosted=%22past-24h%22&sortBy=%22relevance%22&origin=FACETED_SEARCH"
    page.goto(domain + path + params, wait_until="domcontentloaded")
    time.sleep(5)


def get_post_cards(page):
    # Check modern and classic LinkedIn feed card containers
    for selector in [
        'div[data-view-name="feed-full-update"]',
        "div.feed-shared-update-v2",
        'main div[role="listitem"]',
    ]:
        cards = page.locator(selector).all()
        if len(cards) > 0:
            return cards
    return []


def expand_post_if_needed(card):
    # Matches "... more", "more", and "see more" buttons
    more_btns = card.locator(
        "button:has-text('more'), span[role='button']:has-text('more')"
    ).all()
    for btn in more_btns:
        try:
            label = btn.inner_text(timeout=300).strip().lower()
            if label in ("more", "...more", "…more", "see more", "...see more") and btn.is_visible(timeout=300):
                btn.click(force=True)
                time.sleep(random.uniform(0.8, 1.3))
                break
        except Exception:
            continue


def get_post_author(card, full_text: str) -> str:
    for selector in [
        "span.update-components-actor__name span[aria-hidden='true']",
        "span.update-components-actor__name",
        "a[href*='/in/'] span[aria-hidden='true']",
        "a[href*='/company/'] span[aria-hidden='true']",
    ]:
        loc = card.locator(selector).first
        if loc.count() > 0:
            try:
                name = loc.inner_text(timeout=500).strip()
                if name:
                    return name.splitlines()[0].strip()
            except Exception:
                pass

    # Fallback: first non-empty line of the post card
    for line in full_text.splitlines():
        clean = line.strip()
        if clean and clean.lower() not in ("feed post", "promoted"):
            return clean
    return "Unknown Author"


def run():
    job_role = input("Enter the job role to search: ").strip()
    if not job_role:
        print("Job role cannot be empty.")
        return

    seen_posts = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(storage_state="auth.json")
        page = context.new_page()

        print(f"Searching posts for '{job_role}' (Top Match, Past 24h)...")
        open_filtered_search(page, job_role)
        print("Scanning continuously. Press Ctrl + C in terminal to stop.\n")

        try:
            while True:
                cards = get_post_cards(page)
                print(f"[INFO] Visible cards detected: {len(cards)}")

                for card in cards:
                    try:
                        # Scroll card into view so LinkedIn renders its buttons
                        card.scroll_into_view_if_needed(timeout=1500)
                        preview = card.inner_text(timeout=1500).strip()
                        if not preview or len(preview) < 30:
                            continue

                        sig = hash(preview[:120])
                        if sig in seen_posts:
                            continue

                        # Click "... more" to expand full post text
                        expand_post_if_needed(card)
                        full_text = card.inner_text(timeout=1500).strip()

                        seen_posts.add(sig)
                        seen_posts.add(hash(full_text[:120]))

                        author = get_post_author(card, full_text)
                        print(f"[SCANNING] Author: {author}")

                        emails, phones = extractor.extract_contact_details(full_text)

                        if emails or phones:
                            hiring_role = extractor.extract_hiring_role(full_text, job_role)
                            record = {
                                "post_author": author,
                                "searched_role": job_role,
                                "hiring_role": hiring_role,
                                "email_ids": emails,
                                "mobile_numbers": phones,
                                "full_post_text": full_text,
                                "scraped_at": datetime.now(timezone.utc),
                                "status": False,
                            }

                            if database.save_post(record):
                                print(
                                    f"[SAVED] Author: {author} | Role: {hiring_role} | "
                                    f"Emails: {emails} | Phones: {phones}"
                                )
                            else:
                                print(f"[SKIPPED DUPLICATE] {author}")
                    except Exception:
                        continue

                # Scroll down to load more posts
                page.evaluate("window.scrollBy(0, 900)")
                time.sleep(random.uniform(2.5, 4.0))

        except KeyboardInterrupt:
            print("\nStopped by user. Closing browser...")
        finally:
            context.close()
            browser.close()


if __name__ == "__main__":
    run()

