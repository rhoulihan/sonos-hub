"""Silent: one real Deezer lookup, for a well-known song, as the TempoService makes it. Nothing
but that song's artist and title is sent. Runs only with SONOS_HUB_TEMPO_LIVE=1."""

from contextlib import closing

import pytest

from sonos_hub import tempo
from sonos_hub.tempo import DeezerTempo

pytestmark = pytest.mark.live

# The production client, taken before the tests' no_deezer fixture puts an offline one in its place.
_HTTP_CLIENT = tempo.http_client


def test_a_well_known_song_has_a_tempo_on_deezer(tempo_live):
    with closing(_HTTP_CLIENT()) as http:
        bpm = DeezerTempo(http).lookup("Dave Brubeck", "Take Five")
    assert bpm is not None and 100 <= bpm <= 200
