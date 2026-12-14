"""A visible, throw-away browser session in which the user signs in to Spotify."""

from __future__ import annotations

import asyncio
import datetime as _dt
import logging
import re
import subprocess
import sys
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from .. import config

log = logging.getLogger(__name__)

LOGIN_URL = "https://accounts.spotify.com/login?continue=https%3A%2F%2Fopen.spotify.com%2F"
HOME_URL = "https://open.spotify.com/"
LOGOUT_URL = "https://accounts.spotify.com/logout"

_REJECT_COOKIES = re.compile(r"^(reject all|alle ablehnen|tout refuser|rechazar todo|rifiuta tutto)$", re.I)


# Browsers tried in this order. Chrome and Edge are the user's installed browsers
# (a fresh, temporary profile is used – their normal profile is not touched).
# None = Playwright's own Chromium, downloaded automatically the first time it is needed.
BROWSER_ORDER: list[str | None] = ["chrome", "msedge", None]
BROWSER_NAMES = {"chrome": "Google Chrome", "msedge": "Microsoft Edge", "chromium": "Chromium", None: "Chromium (downloaded by the app)"}
_LAUNCH_ARGS = ["--disable-blink-features=AutomationControlled"]


def install_chromium() -> None:
    """Downloads Playwright's Chromium (about 150 MB, once)."""
    log.info("Downloading Chromium for Playwright …")
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)


async def launch_browser(pw: Playwright, channel: str | None = None, headless: bool = False) -> tuple[Browser, str]:
    """Starts the first browser that works: ATW_BROWSER_CHANNEL if set, else Chrome, Edge, own Chromium."""
    order = [channel] if channel else BROWSER_ORDER
    errors = []
    for ch in order:
        try:
            kwargs = {"headless": headless, "args": _LAUNCH_ARGS}
            if ch:
                kwargs["channel"] = ch
            return await pw.chromium.launch(**kwargs), BROWSER_NAMES.get(ch, ch)
        except Exception as exc:  # noqa: BLE001 - not installed / not allowed: try the next one
            errors.append(f"{ch or 'chromium'}: {str(exc).splitlines()[0]}")
    if None in order:
        await asyncio.to_thread(install_chromium)
        return await pw.chromium.launch(headless=headless, args=_LAUNCH_ARGS), BROWSER_NAMES[None]
    raise RuntimeError("No usable browser found. " + " | ".join(errors))


async def find_browser(headless: bool = True) -> str:
    """Checks (and if necessary installs) the browser the app will use; returns its name."""
    pw = await async_playwright().start()
    try:
        browser, name = await launch_browser(pw, config.BROWSER_CHANNEL, headless=headless)
        await browser.close()
        return name
    finally:
        await pw.stop()


class LoginCancelled(RuntimeError):
    """The user closed the browser window before signing in."""


class SpotifySession:
    """Owns one Playwright browser with a fresh, temporary profile.

    Nothing is persisted: when the session is closed, cookies and the login are gone.
    ``logout()`` additionally signs out on Spotify's side before closing.
    """

    def __init__(self, headless: bool = False, channel: str | None = config.BROWSER_CHANNEL):
        self.headless = headless
        self.channel = channel
        self._pw: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.logged_in = False
        self.display_name: str | None = None
        self.browser_name: str | None = None

    # ------------------------------------------------------------------ lifecycle
    @property
    def is_open(self) -> bool:
        return self.page is not None and not self.page.is_closed()

    async def start(self) -> Page:
        if self.is_open:
            return self.page  # type: ignore[return-value]
        await self.close()
        self._pw = await async_playwright().start()
        self.browser, self.browser_name = await launch_browser(self._pw, self.channel, self.headless)
        self.context = await self.browser.new_context(locale="en-US", viewport={"width": 1400, "height": 900})
        self.page = await self.context.new_page()
        return self.page

    async def close(self) -> None:
        for closer in (
            lambda: self.context.close() if self.context else None,
            lambda: self.browser.close() if self.browser else None,
            lambda: self._pw.stop() if self._pw else None,
        ):
            try:
                coro = closer()
                if coro is not None:
                    await coro
            except Exception:  # noqa: BLE001 - closing must never fail
                pass
        self._pw = self.browser = self.context = self.page = None
        self.logged_in = False

    async def logout(self) -> None:
        """Signs out on Spotify's side, then deletes the temporary browser profile."""
        try:
            if self.is_open and self.logged_in:
                await self.page.goto(LOGOUT_URL, timeout=20_000)  # type: ignore[union-attr]
                await self.page.wait_for_timeout(1500)  # type: ignore[union-attr]
        except Exception as exc:  # noqa: BLE001
            log.warning("Spotify logout page failed: %s", exc)
        finally:
            await self.close()

    # --------------------------------------------------------------------- login
    async def _has_session_cookie(self) -> bool:
        if not self.context:
            return False
        try:
            cookies = await self.context.cookies()
        except Exception:  # noqa: BLE001 - browser closed
            return False
        return any(c["name"] == "sp_dc" and c["value"] for c in cookies)

    async def login(self, timeout_s: int = 600) -> None:
        """Opens Spotify's own login page and waits until the user has signed in.

        The password is typed by the user into Spotify's page; this program never sees it.
        """
        page = await self.start()
        if not await self._has_session_cookie():
            await page.goto(LOGIN_URL)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout_s
            while not await self._has_session_cookie():
                if not self.is_open:
                    await self.close()
                    raise LoginCancelled("The Spotify window was closed before signing in.")
                if loop.time() > deadline:
                    raise TimeoutError("Spotify login timed out.")
                await asyncio.sleep(1)
        await page.goto(HOME_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)
        await self.dismiss_cookie_banner()
        self.display_name = await self._detect_display_name()
        self.logged_in = True

    async def dismiss_cookie_banner(self) -> None:
        """Declines non-essential cookies if Spotify's consent banner is shown."""
        page = self.page
        if not page:
            return
        try:
            btn = page.locator("#onetrust-reject-all-handler")
            if await btn.count() and await btn.first.is_visible():
                await btn.first.click()
                return
            btn = page.get_by_role("button", name=_REJECT_COOKIES)
            if await btn.count() and await btn.first.is_visible():
                await btn.first.click()
        except Exception:  # noqa: BLE001 - banner is optional
            pass

    async def _detect_display_name(self) -> str | None:
        try:
            el = self.page.locator('[data-testid="user-widget-link"]')  # type: ignore[union-attr]
            if await el.count():
                name = await el.first.get_attribute("aria-label")
                return name.strip() if name else None
        except Exception:  # noqa: BLE001
            pass
        return None

    # --------------------------------------------------------------------- debug
    async def screenshot(self, name: str) -> Path | None:
        """Saved to ~/.all-time-wrapped/debug when an automation step fails."""
        if not self.is_open:
            return None
        config.ensure_dirs()
        path = config.DEBUG_DIR / f"{_dt.datetime.now():%Y%m%d-%H%M%S}-{name}.png"
        try:
            await self.page.screenshot(path=str(path), full_page=False)  # type: ignore[union-attr]
            return path
        except Exception:  # noqa: BLE001
            return None
