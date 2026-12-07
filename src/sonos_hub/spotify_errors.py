"""Spotify's errors, raised by the sign-in and the library client; the API turns them into codes.

None of their messages ever holds a code, verifier or token.
"""


class SpotifyError(Exception):
    """The base of Spotify's errors. Raised itself when Spotify's reply is one the hub doesn't
    expect (a 400, a 404 for a library list, a body it can't read): trying again won't help."""


class SpotifyNotConfigured(SpotifyError):
    """No Client ID is set (SONOS_HUB_SPOTIFY_CLIENT_ID), so Spotify is off."""

    def __init__(self) -> None:
        super().__init__("Spotify is not set up: SONOS_HUB_SPOTIFY_CLIENT_ID is empty")


class SpotifyNotConnected(SpotifyError):
    """No one is signed in to Spotify, or the sign-in has ended (revoked, or 6 months old)."""

    def __init__(self) -> None:
        super().__init__("not signed in to Spotify")


class SpotifyLoginError(SpotifyError):
    """A sign-in that failed. `reason` is a sentence for the user, saying what to do next."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SpotifyBusy(SpotifyError):
    """Spotify didn't answer usefully just now (rate limit, outage, no connection): try later."""


class SpotifyForbidden(SpotifyError):
    """Spotify refused the hub (403): the app owner's Premium has lapsed, the account isn't on
    the app's user list, or Development Mode doesn't allow the call. Connecting again won't
    help."""

    def __init__(self) -> None:
        super().__init__(
            "Spotify refused the hub: check the app owner's Premium and the app's user list"
        )


class SpotifyLikedEmpty(SpotifyError):
    """Liked Songs was asked to play, but the owner has no liked song the speakers could play."""

    def __init__(self) -> None:
        super().__init__("Liked Songs is empty")
