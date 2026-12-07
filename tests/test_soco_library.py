"""soco_library against a stand-in coordinator: Sonos Favorites, the queue and playing a URI.

The stand-in answers at the UPnP action level, so SoCo's own DIDL parsing runs on top of it.
"""

from functools import partial
from types import SimpleNamespace
from xml.sax.saxutils import escape

import pytest
from soco import SoCo
from soco.music_library import MusicLibrary

from sonos_hub import soco_library
from sonos_hub.gateway import NotSupported, UnknownItem
from sonos_hub.model import Favorite, QueueItem

COORD = "RINCON_000E58A1B2C301400"
BASE_URL = "http://192.168.1.21:1400"
DIDL = (
    '<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/"'
    ' xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/"'
    ' xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/"'
    ' xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">{}</DIDL-Lite>'
)
PLAY = ("Play", [("InstanceID", 0), ("Speed", 1)])


def _reference(title: str, upnp_class: str) -> str:
    """A favorite's resMD: the DIDL of the item or container it plays."""
    return DIDL.format(
        f'<item id="ref" parentID="L" restricted="true"><dc:title>{escape(title)}</dc:title>'
        f"<upnp:class>{upnp_class}</upnp:class>"
        '<desc id="cdudn" nameSpace="urn:schemas-rinconnetworks-com:metadata-1-0/">'
        "SA_RINCON65031_</desc></item>"
    )


def _favorite(n: int, title: str, uri: str, upnp_class: str | None, art: str | None) -> str:
    """One FV:2 entry as a speaker lists it; `upnp_class` None leaves out the resMD."""
    art_tag = f"<upnp:albumArtURI>{escape(art)}</upnp:albumArtURI>" if art else ""
    meta = f"<r:resMD>{escape(_reference(title, upnp_class))}</r:resMD>" if upnp_class else ""
    scheme = uri.split(":", 1)[0]
    return (
        f'<item id="FV:2/{n}" parentID="FV:2" restricted="false">'
        f"<dc:title>{escape(title)}</dc:title>"
        "<upnp:class>object.itemobject.item.sonos-favorite</upnp:class>"
        f'<res protocolInfo="{scheme}:*:*:*">{escape(uri)}</res>{art_tag}'
        f"<r:type>instantPlay</r:type>{meta}</item>"
    )


RADIO_URI = "x-sonosapi-stream:s0000?sid=254&flags=8224&sn=0"
PLAYLIST_URI = "x-rincon-cpcontainer:1006206cspotify%3aplaylist%3aEXAMPLE"
SAVED_URI = "file:///jffs/settings/savedqueues.rsq#3"
ALBUM_URI = "x-rincon-playlist:RINCON_000E58A1B2C301400#A:ALBUM/Example"
TRACK_URI = "x-file-cifs://nas.example/music/track.mp3"
BARE_URI = "x-rincon-mp3radio://example.com/stream"
# id, title, URI, the class of what it plays (None: no resMD), album art
FAVORITES = [
    (
        "1",
        "Example Radio",
        RADIO_URI,
        "object.item.audioItem.audioBroadcast",
        "http://x.example/l.png",
    ),
    ("2", "Morning Jazz", PLAYLIST_URI, "object.container.playlistContainer", "/getaa?s=1&u=jazz"),
    ("3", "Dinner & Wine", SAVED_URI, "object.container.playlistContainer.#PlaylistView", None),
    ("4", "Example Album", ALBUM_URI, "object.container.album.musicAlbum", None),
    ("5", "One Track", TRACK_URI, "object.item.audioItem.musicTrack", None),
    ("6", "Bare Stream", BARE_URI, None, None),
]
FAVORITES_DIDL = DIDL.format(
    "".join(_favorite(int(n), t, uri, cls, art) for n, t, uri, cls, art in FAVORITES)
)


def _track(n: int, title: str) -> str:
    return (
        f'<item id="Q:0/{n}" parentID="Q:0" restricted="true">'
        f'<res protocolInfo="x-file-cifs:*:audio/mpeg:*">x-file-cifs://nas.example/{title}.mp3</res>'
        f"<upnp:albumArtURI>/getaa?s=1&amp;u={title}</upnp:albumArtURI>"
        f"<dc:title>{title}</dc:title><upnp:class>object.item.audioItem.musicTrack</upnp:class>"
        f"<dc:creator>Artist {title}</dc:creator></item>"
    )


class Coordinator:
    """Stands in for soco.SoCo at a group coordinator: its content directory serves FV:2 and a
    queue (Q:0), and the avTransport actions are recorded in `sent` and applied to that queue.

    Every action must get SoCo's explicit argument list: real SoCo, given none, first fetches the
    service description with a fixed 10 s timeout.
    """

    def __init__(self, queue: str = "", favorites: str = FAVORITES_DIDL) -> None:
        self.base_url = BASE_URL
        self.favorites = favorites
        self.queue = list(queue)  # one title per letter
        self.sent: list[tuple[str, list]] = []
        self.browsed: list[dict] = []
        self.contentDirectory = SimpleNamespace(Browse=self._browse)
        actions = (
            "SetAVTransportURI",
            "Seek",
            "Play",
            "AddURIToQueue",
            "RemoveTrackFromQueue",
            "ReorderTracksInQueue",
            "RemoveAllTracksFromQueue",
        )
        self.avTransport = SimpleNamespace(**{a: partial(self._action, a) for a in actions})
        self.music_library = MusicLibrary(self)

    def _browse(self, args: list) -> dict:
        assert isinstance(args, list)
        request = dict(args)
        self.browsed.append(request)
        if request["ObjectID"] == "FV:2":
            count = str(self.favorites.count("<item "))  # resMD's inner items are escaped
            return {
                "Result": self.favorites,
                "NumberReturned": count,
                "TotalMatches": count,
                "UpdateID": "1",
            }
        assert (request["ObjectID"], request["BrowseFlag"]) == ("Q:0", "BrowseDirectChildren")
        start, count = request["StartingIndex"], request["RequestedCount"]
        page = self.queue[start : start + count]
        body = "".join(_track(start + i + 1, t) for i, t in enumerate(page))
        return {
            "Result": DIDL.format(body),
            "NumberReturned": str(len(page)),
            "TotalMatches": str(len(self.queue)),
            "UpdateID": "7",
        }

    def _action(self, action: str, args: list) -> dict:
        assert isinstance(args, list)
        self.sent.append((action, args))
        a = dict(args)
        if action == "AddURIToQueue":
            self.queue.append(a["EnqueuedURI"])
            return {"FirstTrackNumberEnqueued": str(len(self.queue)), "NumTracksAdded": "1"}
        if action == "RemoveTrackFromQueue":
            del self.queue[int(a["ObjectID"].removeprefix("Q:0/")) - 1]
        if action == "ReorderTracksInQueue":
            # Sonos semantics: 1-based; InsertBefore counts in the queue as it was before the move.
            start, count, before = (
                a["StartingIndex"] - 1,
                a["NumberOfTracks"],
                a["InsertBefore"] - 1,
            )
            block = self.queue[start : start + count]
            rest = self.queue[:start] + self.queue[start + count :]
            at = before if before <= start else before - count
            self.queue = rest[:at] + block + rest[at:]
        if action == "RemoveAllTracksFromQueue":
            self.queue.clear()
        return {}


# -- favorites ---------------------------------------------------------------------------------


def test_favorites_are_ids_titles_and_absolute_art():
    assert soco_library.favorites(Coordinator()) == [
        Favorite("FV:2/1", "Example Radio", "http://x.example/l.png"),
        Favorite("FV:2/2", "Morning Jazz", f"{BASE_URL}/getaa?s=1&u=jazz"),
        Favorite("FV:2/3", "Dinner & Wine", None),
        Favorite("FV:2/4", "Example Album", None),
        Favorite("FV:2/5", "One Track", None),
        Favorite("FV:2/6", "Bare Stream", None),
    ]


def test_no_favorites():
    assert soco_library.favorites(Coordinator(favorites=DIDL.format(""))) == []


def _meta(n: str) -> str:
    _, title, _, upnp_class, _ = FAVORITES[int(n) - 1]
    return _reference(title, upnp_class) if upnp_class else ""


@pytest.mark.parametrize(("n", "uri"), [("1", RADIO_URI), ("5", TRACK_URI), ("6", BARE_URI)])
def test_a_stream_or_single_item_favorite_becomes_the_source(n, uri):
    zone = Coordinator(queue="AB")
    soco_library.play_favorite(zone, COORD, f"FV:2/{n}")
    set_uri = [("InstanceID", 0), ("CurrentURI", uri), ("CurrentURIMetaData", _meta(n))]
    assert zone.sent == [("SetAVTransportURI", set_uri), PLAY]
    assert zone.queue == ["A", "B"]


@pytest.mark.parametrize(("n", "uri"), [("2", PLAYLIST_URI), ("3", SAVED_URI), ("4", ALBUM_URI)])
def test_a_container_favorite_is_queued_and_played_from_its_first_track(n, uri):
    zone = Coordinator(queue="AB")
    soco_library.play_favorite(zone, COORD, f"FV:2/{n}")
    assert zone.sent == [
        (
            "AddURIToQueue",
            [
                ("InstanceID", 0),
                ("EnqueuedURI", uri),
                ("EnqueuedURIMetaData", _meta(n)),
                ("DesiredFirstTrackNumberEnqueued", 0),
                ("EnqueueAsNext", 0),
            ],
        ),
        (
            "SetAVTransportURI",
            [
                ("InstanceID", 0),
                ("CurrentURI", f"x-rincon-queue:{COORD}#0"),
                ("CurrentURIMetaData", ""),
            ],
        ),
        ("Seek", [("InstanceID", 0), ("Unit", "TRACK_NR"), ("Target", 3)]),
        PLAY,
    ]
    assert zone.queue == ["A", "B", uri]  # added at the end, nothing cleared


def test_unknown_favorite_sends_nothing():
    zone = Coordinator()
    with pytest.raises(UnknownItem) as e:
        soco_library.play_favorite(zone, COORD, "FV:2/99")
    assert e.value.item_id == "FV:2/99"
    assert zone.sent == []


# A service shortcut (e.g. a music service's station list): the Sonos app opens it as a folder,
# and it has no resource to play.
SHORTCUT = (
    _favorite(7, "Shortcut", "x", "object.container", None)
    .replace('<res protocolInfo="x:*:*:*">x</res>', "")
    .replace("instantPlay", "shortcut")
)


def test_a_favorite_with_nothing_to_play_is_not_listed():
    zone = Coordinator(favorites=FAVORITES_DIDL.replace("</DIDL-Lite>", SHORTCUT + "</DIDL-Lite>"))
    assert [f.id for f in soco_library.favorites(zone)] == [f"FV:2/{n}" for n in "123456"]


def test_playing_a_favorite_with_nothing_to_play_is_not_supported():
    zone = Coordinator(favorites=DIDL.format(SHORTCUT))
    with pytest.raises(NotSupported):
        soco_library.play_favorite(zone, COORD, "FV:2/7")
    assert zone.sent == []


# -- playing a URI -----------------------------------------------------------------------------


def _soco_play_uri(uri: str, title: str, force_radio: bool) -> list:
    """The SetAVTransportURI arguments SoCo's own play_uri(uri, title=...) sends."""
    zone = Coordinator()
    SoCo.play_uri.__wrapped__(zone, uri, title=title, start=False, force_radio=force_radio)
    ((action, args),) = zone.sent
    assert action == "SetAVTransportURI"
    return args


def test_http_station_plays_as_with_socos_force_radio():
    zone = Coordinator()
    soco_library.play_uri(zone, "http://example.com/stream", "Example FM & Co", radio=True)
    expected = _soco_play_uri("http://example.com/stream", "Example FM & Co", force_radio=True)
    assert zone.sent == [("SetAVTransportURI", expected), PLAY]
    assert expected[1] == ("CurrentURI", "x-rincon-mp3radio://example.com/stream")


def test_https_station_keeps_its_url_and_shows_as_a_radio_station():
    zone = Coordinator()
    soco_library.play_uri(zone, "https://example.com/stream?id=1", "Example FM & Co", radio=True)
    radio_meta = _soco_play_uri("http://example.com/stream", "x", force_radio=True)[2][1]
    assert zone.sent == [
        (
            "SetAVTransportURI",
            [
                ("InstanceID", 0),
                ("CurrentURI", "https://example.com/stream?id=1"),
                ("CurrentURIMetaData", radio_meta.replace(">x<", ">Example FM &amp; Co<")),
            ],
        ),
        PLAY,
    ]
    assert "<upnp:class>object.item.audioItem.audioBroadcast</upnp:class>" in radio_meta


@pytest.mark.parametrize("title", ["Song", ""])
def test_plain_uri_plays_as_with_socos_play_uri(title):
    zone = Coordinator()
    soco_library.play_uri(zone, "https://example.com/song.mp3", title, radio=False)
    expected = _soco_play_uri("https://example.com/song.mp3", title, force_radio=False)
    assert zone.sent == [("SetAVTransportURI", expected), PLAY]
    assert expected[1] == ("CurrentURI", "https://example.com/song.mp3")


# -- the queue ---------------------------------------------------------------------------------


def test_queue_items_with_absolute_art():
    assert soco_library.queue(Coordinator(queue="AB")) == [
        QueueItem(0, "A", "Artist A", f"{BASE_URL}/getaa?s=1&u=A"),
        QueueItem(1, "B", "Artist B", f"{BASE_URL}/getaa?s=1&u=B"),
    ]


def test_empty_queue():
    assert soco_library.queue(Coordinator()) == []


def test_queue_is_read_page_by_page(monkeypatch):
    monkeypatch.setattr(soco_library, "QUEUE_PAGE", 2)
    zone = Coordinator(queue="ABCDE")
    assert [(q.index, q.title) for q in soco_library.queue(zone)] == list(enumerate("ABCDE"))
    assert [(b["StartingIndex"], b["RequestedCount"]) for b in zone.browsed] == [
        (0, 2),
        (2, 2),
        (4, 2),
    ]


def test_queue_stops_at_the_limit(monkeypatch):
    monkeypatch.setattr(soco_library, "QUEUE_PAGE", 2)
    monkeypatch.setattr(soco_library, "QUEUE_LIMIT", 3)
    zone = Coordinator(queue="ABCDE")
    assert [q.title for q in soco_library.queue(zone)] == ["A", "B", "C"]
    assert [(b["StartingIndex"], b["RequestedCount"]) for b in zone.browsed] == [(0, 2), (2, 1)]


def test_play_from_queue_plays_the_queue_from_that_track():
    zone = Coordinator(queue="ABC")
    soco_library.play_from_queue(zone, COORD, 1)
    assert zone.sent == [
        (
            "SetAVTransportURI",
            [
                ("InstanceID", 0),
                ("CurrentURI", f"x-rincon-queue:{COORD}#0"),
                ("CurrentURIMetaData", ""),
            ],
        ),
        ("Seek", [("InstanceID", 0), ("Unit", "TRACK_NR"), ("Target", 2)]),
        PLAY,
    ]


def test_remove_from_queue():
    zone = Coordinator(queue="ABC")
    soco_library.remove_from_queue(zone, 1)
    assert zone.sent == [
        ("RemoveTrackFromQueue", [("InstanceID", 0), ("ObjectID", "Q:0/2"), ("UpdateID", 0)])
    ]
    assert zone.queue == ["A", "C"]


@pytest.mark.parametrize(
    ("index", "new_index", "order"),
    [
        (0, 2, "BCA"),
        (2, 0, "CAB"),
        (0, 1, "BAC"),
        (1, 0, "BAC"),
        (1, 2, "ACB"),
    ],
)
def test_move_in_queue(index, new_index, order):
    zone = Coordinator(queue="ABC")
    soco_library.move_in_queue(zone, index, new_index)
    assert "".join(zone.queue) == order


def test_move_sends_sonos_one_based_insert_before():
    zone = Coordinator(queue="ABC")
    soco_library.move_in_queue(zone, 0, 2)  # SoCo's move_in_queue(0, 2) sends the same
    assert zone.sent == [
        (
            "ReorderTracksInQueue",
            [
                ("InstanceID", 0),
                ("StartingIndex", 1),
                ("NumberOfTracks", 1),
                ("InsertBefore", 4),
                ("UpdateID", 0),
            ],
        )
    ]


def test_move_to_the_same_place_sends_nothing():
    zone = Coordinator(queue="ABC")
    soco_library.move_in_queue(zone, 1, 1)
    assert zone.sent == []


def test_clear_queue():
    zone = Coordinator(queue="ABC")
    soco_library.clear_queue(zone)
    assert zone.sent == [("RemoveAllTracksFromQueue", [("InstanceID", 0)])]
    assert zone.queue == []


@pytest.mark.parametrize(
    "call",
    [
        lambda zone: soco_library.play_from_queue(zone, COORD, 3),
        lambda zone: soco_library.play_from_queue(zone, COORD, -1),
        lambda zone: soco_library.remove_from_queue(zone, 3),
        lambda zone: soco_library.move_in_queue(zone, 3, 0),
        lambda zone: soco_library.move_in_queue(zone, 0, 3),
        lambda zone: soco_library.move_in_queue(zone, 0, -1),
    ],
)
def test_index_out_of_range_is_unknown_item_and_sends_nothing(call):
    zone = Coordinator(queue="ABC")
    with pytest.raises(UnknownItem):
        call(zone)
    assert zone.sent == [] and zone.queue == ["A", "B", "C"]
