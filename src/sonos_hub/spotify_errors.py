"""Spotify's errors, raised by the sign-in and the library client; the API turns them into codes.

None of their messages ever holds a code, verifier or token.
"""


class SpotifyNotConfigured(Exception):
    """No Client ID is set (SONOS_HUB_SPOTIFY_CLIENT_ID), so Spotify is off."""

    def __init__(self) -> None:
        super().__init__("Spotify is not set up: SONOS_HUB_SPOTIFY_CLIENT_ID is empty")


class SpotifyNotConnected(Exception):
    """No one is signed in to Spotify, or the sign-in has ended (revoked, or 6 months old)."""

    def __init__(self) -> None:
        super().__init__("not signed in to Spotify")


class SpotifyLoginError(Exception):
    """A sign-in that failed. `reason` is a sentence for the user, saying what to do next."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SpotifyBusy(Exception):
    """Spotify didn't answer usefully just now (rate limit, outage, no connection): try later."""
