"""Open the hosted Lekha in a real browser, so it doesn't fall asleep.

Streamlit Community Cloud puts an app to sleep after 12 hours without
visitors; the next person then waits about a minute for it to wake. A
scheduled GitHub workflow (.github/workflows/wake.yml) runs this a few
times a day. It uses a real (headless) browser, because a visit only
counts when the page opens its live connection, as a person's would.

    python scripts/wake_app.py https://lekha-bookshops.streamlit.app/

If the app is already asleep, it presses "Yes, get this app back up!" and
waits for Lekha's sign-in page. It exits with an error if the page never
appears, so a failed wake-up shows as a failed run on GitHub. It only
opens the sign-in page: it never signs in and reads no data.

Locally, set LEKHA_BROWSER_CHANNEL=msedge to use Microsoft Edge instead
of Playwright's own Chromium.
"""

import os
import sys

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

WAKE_BUTTON = "Yes, get this app back up!"
SIGN_IN_TITLE = "Sign in · Lekha"     # the page's title once Lekha is up
WAIT_MS = 180_000                     # waking can take a minute or two


def wake(url: str) -> str:
    """Open the app; wake it if asleep. Returns what happened, in words."""
    if not url.startswith("https://"):
        raise ValueError("The app's address must start with https://")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("LEKHA_BROWSER_CHANNEL") or None)
        try:
            page = browser.new_page()
            page.goto(url, timeout=WAIT_MS)
            woke = False
            button = page.get_by_role("button", name=WAKE_BUTTON)
            try:
                button.wait_for(state="visible", timeout=15_000)
                button.click()
                woke = True
            except PlaywrightTimeout:
                pass                      # awake already: no button
            page.wait_for_function(f"document.title.startsWith({SIGN_IN_TITLE!r})", timeout=WAIT_MS)
            return "It was asleep; woke it up." if woke else "It was awake."
        finally:
            browser.close()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Usage: python scripts/wake_app.py <the app's https:// address>")
        return 2
    try:
        print(wake(argv[0]))
    except PlaywrightTimeout:
        print("Lekha's sign-in page didn't appear in time.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
