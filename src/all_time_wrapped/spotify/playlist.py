"""Creates the 'all-time-wrapped' playlist by clicking through the web player.

This avoids Spotify's developer API (which needs a registered app, a Premium owner and an
allow-list of at most five users). The flip side: the web player's layout can change.
Every step therefore has fallbacks, saves a screenshot to ~/.all-time-wrapped/debug when
it fails, and the caller can always fall back to the plain list of track links.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from playwright.async_api import Locator, Page

from .session import HOME_URL, SpotifySession

log = logging.getLogger(__name__)

_CREATE = re.compile(r"^(create|create playlist|create playlist or folder|erstellen|playlist oder ordner erstellen)$", re.I)
_MENU_PLAYLIST = re.compile(r"^\s*playlist", re.I)
_ADD_TO_PLAYLIST = re.compile(r"^(add to playlist|zur playlist hinzufügen|zu playlist hinzufügen)", re.I)
_FIND_PLAYLIST = re.compile(r"(find a playlist|playlist finden|playlist suchen|search)", re.I)
_MAKE_PRIVATE = re.compile(r"^(make private|privat machen|als privat festlegen|privat schalten)", re.I)
_MAKE_PUBLIC = re.compile(r"^(make public|öffentlich machen|als öffentlich festlegen|öffentlich schalten)", re.I)
_EDIT_DETAILS = re.compile(r"^(edit details|details bearbeiten)", re.I)
_SAVE = re.compile(r"^(save|speichern)$", re.I)
_DELETE = re.compile(r"^(delete|löschen)$", re.I)
_DONT_ADD = re.compile(r"^(don't add|don’t add|nicht hinzufügen|skip)", re.I)
_PLAYLIST_URL = re.compile(r"/playlist/([A-Za-z0-9]{22})")
_LIB_SEARCH = re.compile(r"^(search in your library|in deiner bibliothek suchen)$", re.I)
_CHOOSE_PHOTO = re.compile(r"(choose photo|change photo|edit photo|foto auswählen|foto ändern|bild auswählen)", re.I)
COVER = Path(__file__).resolve().parent.parent / "assets" / "cover.jpg"

# all of the user's playlists in the "Your Library" sidebar whose title equals the name
_LIBRARY_MATCH_JS = r"""
(name) => {
  const want = name.trim().toLowerCase(), out = new Set();
  document.querySelectorAll('[aria-labelledby*="listrow-title-spotify:playlist:"]').forEach(el => {
    const m = (el.getAttribute('aria-labelledby') || '').match(/listrow-title-spotify:playlist:([A-Za-z0-9]{22})/);
    if (!m) return;
    const t = document.getElementById('listrow-title-spotify:playlist:' + m[1]);
    if (t && t.textContent.trim().toLowerCase() === want) out.add(m[1]);
  });
  return [...out];
}
"""


class PlaylistAutomationError(RuntimeError):
    def __init__(self, step: str, detail: str, screenshot: str | None = None):
        super().__init__(f"{step}: {detail}" + (f" (screenshot: {screenshot})" if screenshot else ""))
        self.step = step
        self.screenshot = screenshot


@dataclass
class PlaylistResult:
    playlist_id: str
    name: str
    added: int = 0
    failed: list[str] = field(default_factory=list)
    private: bool | None = None
    cover: bool = False
    settings_shared: bool = False

    @property
    def url(self) -> str:
        return f"https://open.spotify.com/playlist/{self.playlist_id}"


async def _first_visible(*locators: Locator, timeout: int = 8000) -> Locator | None:
    """Returns the first locator that becomes visible, polling all of them."""
    import asyncio

    loop = asyncio.get_running_loop()
    end = loop.time() + timeout / 1000
    while loop.time() < end:
        for loc in locators:
            try:
                if await loc.count() and await loc.first.is_visible():
                    return loc.first
            except Exception:  # noqa: BLE001
                pass
        await asyncio.sleep(0.25)
    return None


def _action_bar_more(page: Page) -> tuple[Locator, ...]:
    return (
        page.locator('main [data-testid="action-bar-row"] [data-testid="more-button"]'),
        page.locator('main [data-testid="action-bar"] [data-testid="more-button"]'),
        page.locator('main [data-testid="more-button"]'),
    )


async def _menu_item(page: Page, pattern: re.Pattern, timeout: int = 5000) -> Locator | None:
    return await _first_visible(
        page.get_by_role("menuitem", name=pattern),
        page.locator('[role="menu"] button, [role="menu"] [role="menuitem"]').filter(has_text=pattern),
        timeout=timeout,
    )


async def _fail(session: SpotifySession, step: str, detail: str) -> PlaylistAutomationError:
    shot = await session.screenshot(f"playlist-{step}")
    return PlaylistAutomationError(step, detail, str(shot) if shot else None)


# ---------------------------------------------------------------------- steps
async def create_empty_playlist(session: SpotifySession) -> str:
    page = session.page
    assert page is not None
    await page.goto(HOME_URL, wait_until="domcontentloaded")
    await page.wait_for_timeout(2500)
    await session.dismiss_cookie_banner()
    create = await _first_visible(
        page.locator('[data-testid="create-playlist-button"]'),
        page.locator("nav, aside").get_by_role("button", name=_CREATE),
        page.get_by_role("button", name=_CREATE),
        timeout=10_000,
    )
    if not create:
        raise await _fail(session, "create", "Could not find the 'Create' button in Your Library.")
    await create.click()
    # Newer layouts open a small menu (Playlist / Folder / Blend), older ones create directly.
    item = await _menu_item(page, _MENU_PLAYLIST, timeout=3000)
    if item:
        await item.click()
    try:
        await page.wait_for_url(_PLAYLIST_URL, timeout=15_000)
    except Exception as exc:  # noqa: BLE001
        raise await _fail(session, "create", f"No new playlist page opened ({exc}).")
    m = _PLAYLIST_URL.search(page.url)
    assert m
    await page.wait_for_timeout(1500)
    return m.group(1)


async def _upload_cover(session: SpotifySession, cover: Path) -> bool:
    """Sets the playlist picture inside the open 'Edit details' dialog. Not fatal if it fails."""
    page = session.page
    assert page is not None
    try:
        file_input = page.locator('[role="dialog"] input[type="file"], input[type="file"][accept*="image"]')
        if await file_input.count():
            await file_input.first.set_input_files(str(cover))
        else:
            button = await _first_visible(
                page.locator('[role="dialog"] [data-testid="edit-image-button"]'),
                page.locator('[role="dialog"]').get_by_role("button", name=_CHOOSE_PHOTO),
                timeout=2500,
            )
            if not button:
                await _fail(session, "cover", "No way to choose a picture in 'Edit details'.")
                return False
            async with page.expect_file_chooser(timeout=6000) as chooser:
                await button.click()
            await (await chooser.value).set_files(str(cover))
        await page.wait_for_timeout(2000)
        return True
    except Exception as exc:  # noqa: BLE001
        await _fail(session, "cover", f"Setting the picture failed: {exc}")
        return False


async def edit_details(session: SpotifySession, name: str, cover: Path | None = None) -> bool:
    """Renames the open playlist and sets its picture. Returns whether the picture was set."""
    page = session.page
    assert page is not None
    name_input = page.locator('[data-testid="playlist-edit-details-name-input"]')
    title = await _first_visible(page.locator('main [data-testid="entityTitle"] button'), page.locator("main h1"), timeout=8000)
    if title:
        await title.click()
    if not await _first_visible(name_input, timeout=4000):
        more = await _first_visible(*_action_bar_more(page))
        if more:
            await more.click()
            item = await _menu_item(page, _EDIT_DETAILS)
            if item:
                await item.click()
    field_ = await _first_visible(name_input, page.locator('[role="dialog"] input[type="text"]'), timeout=6000)
    if not field_:
        raise await _fail(session, "rename", "The 'Edit details' dialog did not open.")
    await field_.fill(name)
    cover_ok = await _upload_cover(session, cover) if cover and cover.exists() else False
    save = await _first_visible(
        page.locator('[data-testid="playlist-edit-details-save-button"]'),
        page.locator('[role="dialog"]').get_by_role("button", name=_SAVE),
        timeout=4000,
    )
    if not save:
        raise await _fail(session, "rename", "No Save button in the 'Edit details' dialog.")
    await save.click()
    try:
        await page.locator("main h1").filter(has_text=name).first.wait_for(timeout=10_000)
    except Exception:  # noqa: BLE001
        raise await _fail(session, "rename", "The new name did not appear.")
    return cover_ok


async def find_playlists_by_name(session: SpotifySession, name: str) -> list[str]:
    """Ids of the user's playlists called ``name`` (case-insensitive), via the library search."""
    page = session.page
    assert page is not None
    await page.goto(HOME_URL, wait_until="domcontentloaded")
    await page.wait_for_timeout(2500)
    await session.dismiss_cookie_banner()
    search = await _first_visible(
        page.get_by_role("button", name=_LIB_SEARCH),
        page.locator('[aria-label="Search in Your Library"], [aria-label="In deiner Bibliothek suchen"]'),
        timeout=5000,
    )
    if search:
        await search.click()
        box = await _first_visible(
            page.get_by_placeholder(_LIB_SEARCH),
            page.locator('nav input[type="text"], nav input[type="search"], aside input[type="text"], aside input[type="search"]'),
            timeout=4000,
        )
        if box:
            await box.fill(name)
            await page.wait_for_timeout(1500)
    else:
        await _fail(session, "library-search", "No 'Search in Your Library' button; only visible playlists are checked.")
    try:
        return await page.evaluate(_LIBRARY_MATCH_JS, name)
    finally:
        await page.keyboard.press("Escape")


async def make_private(session: SpotifySession) -> bool | None:
    """True = made private, False = already private, None = option not found."""
    page = session.page
    assert page is not None
    more = await _first_visible(*_action_bar_more(page))
    if not more:
        await _fail(session, "private", "No '…' menu on the playlist page.")
        return None
    await more.click()
    item = await _menu_item(page, _MAKE_PRIVATE, timeout=4000)
    if item:
        await item.click()
        await page.wait_for_timeout(1000)
        return True
    already = await _menu_item(page, _MAKE_PUBLIC, timeout=1000)
    await page.keyboard.press("Escape")
    if already:
        return False
    await _fail(session, "private", "No 'Make private' option in the menu.")
    return None


async def add_track(session: SpotifySession, track_id: str, playlist_name: str) -> None:
    page = session.page
    assert page is not None
    await page.goto(f"https://open.spotify.com/track/{track_id}", wait_until="domcontentloaded")
    more = await _first_visible(*_action_bar_more(page), timeout=15_000)
    if not more:
        raise await _fail(session, f"add-{track_id}", "No '…' menu on the track page.")
    await more.click()
    item = await _menu_item(page, _ADD_TO_PLAYLIST)
    if not item:
        await page.keyboard.press("Escape")
        raise await _fail(session, f"add-{track_id}", "No 'Add to playlist' entry.")
    await item.click()
    search = await _first_visible(
        page.locator('[role="menu"] input'),
        page.get_by_placeholder(_FIND_PLAYLIST),
        timeout=3000,
    )
    if search:
        await search.fill(playlist_name)
        await page.wait_for_timeout(500)
    target = await _first_visible(
        page.locator('[role="menu"]').get_by_role("menuitem", name=playlist_name, exact=True),
        page.locator('[role="menu"] button, [role="menu"] [role="menuitem"]').filter(
            has_text=re.compile(rf"^\s*{re.escape(playlist_name)}\s*$")
        ),
        timeout=5000,
    )
    if not target:
        await page.keyboard.press("Escape")
        raise await _fail(session, f"add-{track_id}", f"Playlist '{playlist_name}' not offered in the menu.")
    await target.click()
    # Spotify asks before adding a duplicate; never add twice.
    dup = await _first_visible(page.get_by_role("button", name=_DONT_ADD), timeout=800)
    if dup:
        await dup.click()
    await page.wait_for_timeout(400)


async def delete_playlist(session: SpotifySession, playlist_id: str) -> bool:
    """Deletes one of *our own* earlier all-time-wrapped playlists (caller asks the user first)."""
    page = session.page
    assert page is not None
    await page.goto(f"https://open.spotify.com/playlist/{playlist_id}", wait_until="domcontentloaded")
    more = await _first_visible(*_action_bar_more(page), timeout=12_000)
    if not more:
        return False
    await more.click()
    item = await _menu_item(page, _DELETE, timeout=4000)
    if not item:
        await page.keyboard.press("Escape")
        return False
    await item.click()
    confirm = await _first_visible(page.locator('[role="dialog"]').get_by_role("button", name=_DELETE), timeout=4000)
    if not confirm:
        return False
    await confirm.click()
    await page.wait_for_timeout(1500)
    return True


async def create_playlist_with_tracks(
    session: SpotifySession,
    name: str,
    track_ids: list[str],
    progress: Callable[[int, int, str], None] | None = None,
    cover: Path | None = COVER,
) -> PlaylistResult:
    if progress:
        progress(0, len(track_ids), "Creating the playlist")
    pid = await create_empty_playlist(session)
    result = PlaylistResult(playlist_id=pid, name=name)
    result.cover = await edit_details(session, name, cover)
    result.private = await make_private(session)
    for i, tid in enumerate(track_ids, start=1):
        try:
            await add_track(session, tid, name)
            result.added += 1
        except Exception as exc:  # noqa: BLE001 - retry once, then record and continue
            log.warning("Adding %s failed once: %s", tid, exc)
            try:
                await add_track(session, tid, name)
                result.added += 1
            except Exception as exc2:  # noqa: BLE001
                log.warning("Adding %s failed: %s", tid, exc2)
                result.failed.append(tid)
                if len(result.failed) >= 5 and result.added == 0:
                    raise PlaylistAutomationError("add", "Adding songs does not work in this Spotify layout.") from exc2
        if progress:
            progress(i, len(track_ids), f"Added {result.added} of {len(track_ids)} songs")
    return result
