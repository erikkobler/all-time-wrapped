"""A tiny fake of the Spotify web player for testing the browser automation offline.

It only mimics the elements the automation relies on (data-testids, roles, labels). It
cannot prove that the real web player still looks like this – it catches bugs in our code.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

WRAPPED = {2019: "37i9dQZF1Et903B6yujKbQ", 2020: "37i9dQZF1EM4Gq4wyhF3De"}
LOOKALIKE = "5ZzzzzzzzzzzzzzzzzzzzZ"
NEW_ID = "0NewPlaylistAAAAAAAAAA"

_MENU_JS = """
function openMenu(items){ closeMenu(); const m=document.createElement('div'); m.setAttribute('role','menu'); m.id='ctx';
  items.forEach(([label,fn])=>{ const b=document.createElement('button'); b.setAttribute('role','menuitem'); b.textContent=label; b.onclick=fn; m.appendChild(b); });
  document.body.appendChild(m); return m; }
function closeMenu(){ const m=document.getElementById('ctx'); if(m) m.remove(); }
document.addEventListener('keydown',e=>{ if(e.key==='Escape') closeMenu(); });
"""


class MockSpotify:
    def __init__(self) -> None:
        self.logged_in = False
        self.playlist_name = "My Playlist #1"
        self.private = False
        self.added: list[str] = []
        self.deleted: list[str] = []
        self.logged_out = False
        self.covers: list[str] = []
        self.library: dict[str, str] = {}  # the user's own playlists: id -> name

    async def install(self, context) -> None:
        await context.route(re.compile(r"https://(accounts|open)\.spotify\.com/.*"), self._handle)

    def _page(self, body: str, title: str = "Spotify", script: str = "") -> str:
        return f"<!doctype html><html><head><title>{title}</title></head><body>{body}<script>{_MENU_JS}{script}</script></body></html>"

    async def _handle(self, route) -> None:
        url = route.request.url
        path = re.sub(r"^https://[^/]+", "", url).split("?")[0]
        html = None
        if "/mock/add/" in path:
            self.added.append(path.rsplit("/", 1)[1])
            return await route.fulfill(status=204, body="")
        if "/mock/" in path:
            action = path.rsplit("/", 1)[1]
            if action == "rename":
                self.playlist_name = unquote(re.search(r"name=([^&]*)", url).group(1))
                self.library[NEW_ID] = self.playlist_name
            elif action == "cover":
                self.covers.append(NEW_ID)
            elif action == "private":
                self.private = True
            elif action == "delete":
                pid = re.search(r"id=([^&]*)", url).group(1)
                self.deleted.append(pid)
                self.library.pop(pid, None)
            return await route.fulfill(status=204, body="")
        if url.startswith("https://accounts.spotify.com/login"):
            # simulates the user typing their password and pressing "Log in" after a moment
            html = self._page("<h1>Log in to Spotify</h1>", script="setTimeout(()=>{document.cookie='sp_dc=secret; path=/; domain=.spotify.com'; location.href='https://open.spotify.com/';},800);")
            self.logged_in = True
        elif url.startswith("https://accounts.spotify.com/logout"):
            self.logged_out = True
            html = self._page("<h1>Logged out</h1>")
        elif path in ("/", ""):
            rows = "".join(f'<div role="row" aria-labelledby="listrow-title-spotify:playlist:{pid} listrow-subtitle-spotify:playlist:{pid}"><span id="listrow-title-spotify:playlist:{pid}">{name}</span><span>Playlist</span></div>' for pid, name in self.library.items())
            html = self._page(
                '<nav><button aria-label="Create">+</button><button aria-label="Search in Your Library">🔍</button>'
                f'<div id="lib">{rows}</div></nav><main><h1>Home</h1>'
                '<a data-testid="user-widget-link" aria-label="erk" href="/user/erk">erk</a></main>',
                script=f"document.querySelector('nav button').onclick=()=>openMenu([['Playlist\\nCreate a playlist with songs or episodes',()=>location.href='/playlist/{NEW_ID}'],['Folder',()=>{{}}]]);"
                "document.querySelector('[aria-label=\"Search in Your Library\"]').onclick=()=>{const i=document.createElement('input');i.type='text';i.placeholder='Search in Your Library';document.querySelector('nav').appendChild(i);};",
            )
        elif path.startswith("/search/"):
            q = unquote(path.split("/")[2])
            year = re.search(r"20\d\d", q).group(0)
            cards = ""
            if int(year) in WRAPPED:
                cards += f'<div><a href="/playlist/{LOOKALIKE}">Your Top Songs {year}</a><div>By someuser</div></div>'
                cards += f'<div><a href="/playlist/{WRAPPED[int(year)]}">Your Top Songs {year}</a><div>Spotify</div></div>'
            cards += f'<div><a href="/playlist/37i9dQZF1DXglobal{year}aa">Top Songs {year} - Global</a><div>Spotify</div></div>'
            html = self._page(f"<main>{cards}</main>", title="Search")
        elif path.startswith("/playlist/"):
            pid = path.split("/")[2]
            if pid in WRAPPED.values():
                year = [y for y, i in WRAPPED.items() if i == pid][0]
                rows = "".join(
                    f'<div role="row" aria-rowindex="{i + 2}"><div data-testid="tracklist-row">'
                    f'<a data-testid="internal-track-link" href="/track/T{year}{i:017d}">Song {year}-{i + 1}</a>'
                    f'<a href="/artist/x">Artist {i % 3}</a><a href="/album/y">Album</a></div></div>'
                    for i in range(5)
                )
                html = self._page(f'<main><h1>Your Top Songs {year}</h1><div>Made for erk · 5 songs</div><div style="height:300px;overflow:auto"><div role="grid">{rows}</div></div></main>', title=f"Your Top Songs {year} | Spotify Playlist")
            else:
                html = self._page(
                    f'<main><div data-testid="entityTitle"><button><h1>{self.library.get(pid, self.playlist_name)}</h1></button></div>'
                    '<div data-testid="action-bar-row"><button data-testid="more-button">…</button></div></main>',
                    title=f"{self.library.get(pid, self.playlist_name)} | Spotify Playlist",
                    script=f"""
                    document.querySelector('[data-testid="entityTitle"] button').onclick=()=>{{
                      const d=document.createElement('div'); d.setAttribute('role','dialog');
                      d.innerHTML='<input type="file" accept="image/jpeg,image/png" style="display:none"><input data-testid="playlist-edit-details-name-input" type="text"><button data-testid="playlist-edit-details-save-button">Save</button>';
                      d.querySelector('input[type=file]').onchange=()=>fetch('/mock/cover');
                      document.body.appendChild(d);
                      d.querySelector('button').onclick=async()=>{{ const n=d.querySelector('[data-testid="playlist-edit-details-name-input"]').value; await fetch('/mock/rename?name='+encodeURIComponent(n)); document.querySelector('main h1').textContent=n; d.remove(); }};
                    }};
                    document.querySelector('[data-testid="more-button"]').onclick=()=>openMenu([
                      ['Edit details',()=>{{}}],['Make private',async()=>{{await fetch('/mock/private'); closeMenu();}}],
                      ['Delete',()=>{{ closeMenu(); const d=document.createElement('div'); d.setAttribute('role','dialog'); d.innerHTML='<button>Cancel</button><button>Delete</button>'; document.body.appendChild(d);
                         d.querySelectorAll('button')[1].onclick=async()=>{{await fetch('/mock/delete?id={pid}'); d.remove();}}; }}]]);
                    """,
                )
        elif path.startswith("/track/"):
            tid = path.split("/")[2]
            name = self.playlist_name
            html = self._page(
                '<main><h1>Track</h1><div data-testid="action-bar-row"><button data-testid="more-button">…</button></div></main>',
                script=f"""
                document.querySelector('[data-testid="more-button"]').onclick=()=>{{
                  const m=openMenu([['Add to playlist',()=>{{
                    const sub=document.createElement('div'); sub.setAttribute('role','menu');
                    sub.innerHTML='<input placeholder="Find a playlist"><button role="menuitem">Liked Songs</button><button role="menuitem">{name}</button>';
                    document.body.appendChild(sub);
                    sub.querySelectorAll('button')[1].onclick=async()=>{{ await fetch('/mock/add/{tid}'); sub.remove(); closeMenu(); }};
                  }}],['Go to artist',()=>{{}}]]);
                }};""",
            )
        if html is None:
            return await route.fulfill(status=404, body="not found")
        await route.fulfill(status=200, content_type="text/html", body=html)
