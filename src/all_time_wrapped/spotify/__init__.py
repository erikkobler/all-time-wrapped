"""Browser automation of the Spotify web player (Playwright).

Spotify's Web API no longer returns Spotify-owned playlists such as the Wrapped ones to
regular developer apps, so everything here works through the normal web player, in a
visible browser window in which the user signs in themselves.
"""

from .session import LoginCancelled, SpotifySession

__all__ = ["SpotifySession", "LoginCancelled"]
