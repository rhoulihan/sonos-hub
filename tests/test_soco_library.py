"""soco_library against a stand-in coordinator: Sonos Favorites, the queue and playing a URI.

The stand-in answers at the UPnP action level, so SoCo's own DIDL parsing runs on top of it.
"""

import logging
from functools import partial
from types import SimpleNamespace
from xml.sax.saxutils import escape

import pytest
import soco
from requests.exceptions import ConnectTimeout, ReadTimeout
from soco import SoCo
from soco.exceptions import SoCoUPnPException
from soco.music_library import MusicLibrary
from soco.plugins.sharelink import ShareLinkPlugin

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


# Queue entries' lengths, by title, as their resource's duration; a title not here has none.
DURATIONS = {"L": "0:02:41", "Z": "0:00:00"}


def _track(n: int, title: str) -> str:
    duration = f' duration="{DURATIONS[title]}"' if title in DURATIONS else ""
    return (
        f'<item id="Q:0/{n}" parentID="Q:0" restricted="true">'
        f'<res protocolInfo="x-file-cifs:*:audio/mpeg:*"{duration}>'
        f"x-file-cifs://nas.example/{title}.mp3</res>"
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
        self.source = ""  # the transport's CurrentURI (GetMediaInfo)
        self.track_number = 0  # the current track, 1-based (GetPositionInfo)
        self.expands: dict[str, list[str]] = {}  # an enqueued URI -> the entries it becomes
        self.refuse: set[str] = set()  # enqueued URIs answered with a UPnP fault
        self.add_reply: object = None  # AddURIToQueue's reply, if not the usual one
        self.fail: dict[str, Exception] = {}  # an action -> what it raises, once recorded
        self.sent: list[tuple[str, list]] = []
        self.options: list[tuple[str, dict]] = []  # keyword options an action was sent with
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
            "RemoveTrackRangeFromQueue",
            "GetMediaInfo",
            "GetPositionInfo",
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

    def _action(self, action: str, args: list, **options) -> object:
        assert isinstance(args, list)
        self.sent.append((action, args))
        if options:
            self.options.append((action, options))
        if action in self.fail:
            raise self.fail[action]
        a = dict(args)
        if action == "AddURIToQueue":
            uri = a["EnqueuedURI"]
            if uri in self.refuse:
                raise SoCoUPnPException("UPnP Error 800 received: refused", "800", "<x/>")
            # Sonos semantics: DesiredFirstTrackNumberEnqueued is 1-based, 0 adds at the end.
            entries = self.expands.get(uri, [uri])
            position = a["DesiredFirstTrackNumberEnqueued"]
            at = len(self.queue) if position == 0 else position - 1
            self.queue[at:at] = entries
            if self.add_reply is not None:
                return self.add_reply
            return {
                "FirstTrackNumberEnqueued": str(at + 1),
                "NumTracksAdded": str(len(entries)),
                "NewQueueLength": str(len(self.queue)),
            }
        if action == "RemoveTrackRangeFromQueue":
            start = a["StartingIndex"] - 1
            del self.queue[start : start + a["NumberOfTracks"]]
            return {"NewUpdateID": "8"}
        if action == "GetMediaInfo":
            return {"NrTracks": str(len(self.queue)), "CurrentURI": self.source}
        if action == "GetPositionInfo":
            return {"Track": str(self.track_number), "TrackURI": ""}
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


def test_https_station_plays_as_mp3radio_with_its_https_url_and_shows_as_a_radio_station():
    # An S1 speaker refuses a bare https:// URI (UPnP 714) but plays
    # x-rincon-mp3radio://https://… (checked live on S1 57.23, AAC and MP3 streams, 2026-12-07).
    zone = Coordinator()
    soco_library.play_uri(zone, "https://example.com/stream?id=1", "Example FM & Co", radio=True)
    radio_meta = _soco_play_uri("http://example.com/stream", "x", force_radio=True)[2][1]
    assert zone.sent == [
        (
            "SetAVTransportURI",
            [
                ("InstanceID", 0),
                ("CurrentURI", "x-rincon-mp3radio://https://example.com/stream?id=1"),
                ("CurrentURIMetaData", radio_meta.replace(">x<", ">Example FM &amp; Co<")),
            ],
        ),
        PLAY,
    ]
    assert "<upnp:class>object.item.audioItem.audioBroadcast</upnp:class>" in radio_meta


@pytest.mark.parametrize(
    ("uri", "url"),
    [
        ("x-rincon-mp3radio://example.com/stream", "http://example.com/stream"),
        ("x-rincon-mp3radio://https://example.com/stream?id=1", "https://example.com/stream?id=1"),
        ("https://example.com/live", "https://example.com/live"),  # as earlier hubs sent it
        ("http://example.com/live", "http://example.com/live"),
        ("x-rincon-queue:RINCON_000E58A1B2C301400#0", None),
        ("x-sonosapi-stream:s1234?sid=254", None),
    ],
)
def test_stream_url_reads_back_what_radio_source_sends(uri, url):
    assert soco_library.stream_url(uri) == url


@pytest.mark.parametrize("url", ["http://example.com/a", "https://example.com/b?x=1"])
def test_radio_source_and_stream_url_round_trip(url):
    assert soco_library.stream_url(soco_library.radio_source(url, "Example FM")[0]) == url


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


def test_queue_items_have_their_length_when_the_speaker_gives_one():
    items = soco_library.queue(Coordinator(queue="LAZ"))
    assert [(q.title, q.duration_s) for q in items] == [("L", 161), ("A", None), ("Z", None)]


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


# -- playing Spotify (Sonos's ShareLink) -------------------------------------------------------

MIX = "spotify:playlist:EXAMPLEMIX"
ALBUM = "spotify:album:EXAMPLEALBUM"
SONG = "spotify:track:EXAMPLETRACK"
# What ShareLink enqueues for each: a playlist or an album is a container the speaker expands.
ENQUEUED = {
    MIX: "x-rincon-cpcontainer:1006206cspotify%3aplaylist%3aEXAMPLEMIX",
    ALBUM: "x-rincon-cpcontainer:1004206cspotify%3aalbum%3aEXAMPLEALBUM",
    SONG: "spotify%3atrack%3aEXAMPLETRACK",
}
QUEUE_SOURCE = f"x-rincon-queue:{COORD}#0"
PLAY_QUEUE = [
    (
        "SetAVTransportURI",
        [("InstanceID", 0), ("CurrentURI", QUEUE_SOURCE), ("CurrentURIMetaData", "")],
    ),
    ("Seek", [("InstanceID", 0), ("Unit", "TRACK_NR"), ("Target", 1)]),
    PLAY,
]


def _remove_range(start: int, count: int) -> tuple[str, list]:
    return (
        "RemoveTrackRangeFromQueue",
        [("InstanceID", 0), ("UpdateID", 0), ("StartingIndex", start), ("NumberOfTracks", count)],
    )


def _skips(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "sonos_hub.soco_library"]


def _spotify_zone(queue: str = "") -> Coordinator:
    """A coordinator on which the playlist becomes entries M1 and M2, the album A1, the track S."""
    zone = Coordinator(queue=queue)
    zone.expands = {ENQUEUED[MIX]: ["M1", "M2"], ENQUEUED[ALBUM]: ["A1"], ENQUEUED[SONG]: ["S"]}
    return zone


def _actions(zone: Coordinator) -> list[str]:
    return [action for action, _ in zone.sent]


def _adds(zone: Coordinator) -> list[tuple[str, int, int]]:
    """(EnqueuedURI, DesiredFirstTrackNumberEnqueued, EnqueueAsNext) of each AddURIToQueue."""
    return [
        (a["EnqueuedURI"], a["DesiredFirstTrackNumberEnqueued"], a["EnqueueAsNext"])
        for a in (dict(args) for action, args in zone.sent if action == "AddURIToQueue")
    ]


def test_each_uri_is_added_as_sonos_sharelink_adds_it():
    zone = _spotify_zone()
    assert soco_library.play_spotify(zone, COORD, [MIX, SONG], "end") == 2  # URIs that went in
    reference = Coordinator()
    for uri in (MIX, SONG):
        ShareLinkPlugin(reference).add_share_link_to_queue(uri)
    assert zone.sent == reference.sent


def test_replace_appends_in_order_then_removes_the_old_queue_in_one_call_and_plays_the_new():
    zone = _spotify_zone(queue="XY")
    soco_library.play_spotify(zone, COORD, [MIX, SONG], "replace")
    assert zone.queue == ["M1", "M2", "S"]
    assert _adds(zone) == [(ENQUEUED[MIX], 0, 0), (ENQUEUED[SONG], 0, 0)]
    assert zone.sent[2:] == [_remove_range(1, 2), *PLAY_QUEUE]
    assert len(zone.sent) == 6


def test_replace_of_an_empty_queue_removes_nothing():
    zone = _spotify_zone()
    soco_library.play_spotify(zone, COORD, [SONG], "replace")
    assert zone.queue == ["S"]
    assert zone.sent[1:] == PLAY_QUEUE
    assert len(zone.sent) == 4


def test_next_inserts_after_the_current_track_in_the_given_order_and_plays_nothing():
    zone = _spotify_zone(queue="ABCD")
    zone.source, zone.track_number = QUEUE_SOURCE, 2
    soco_library.play_spotify(zone, COORD, [MIX, SONG], "next")
    assert zone.queue == ["A", "B", "M1", "M2", "S", "C", "D"]
    assert zone.sent[:2] == [
        ("GetMediaInfo", [("InstanceID", 0)]),
        ("GetPositionInfo", [("InstanceID", 0), ("Channel", "Master")]),
    ]
    # Each goes in at the same place, the last first, so they end up in the given order.
    assert _adds(zone) == [(ENQUEUED[SONG], 3, 1), (ENQUEUED[MIX], 3, 1)]
    assert len(zone.sent) == 4


@pytest.mark.parametrize(
    ("source", "track_number", "queue", "order"),
    [
        ("x-sonosapi-stream:s0000?sid=254&flags=8224&sn=0", 1, "AB", ["S", "A", "B"]),  # radio
        ("", 0, "AB", ["S", "A", "B"]),  # nothing has played yet
        (QUEUE_SOURCE, 0, "", ["S"]),  # the queue is empty
    ],
    ids=["radio", "no-source", "empty-queue"],
)
def test_next_without_a_queue_track_playing_goes_to_the_front(source, track_number, queue, order):
    zone = _spotify_zone(queue=queue)
    zone.source, zone.track_number = source, track_number
    soco_library.play_spotify(zone, COORD, [SONG], "next")
    assert zone.queue == order
    assert _adds(zone) == [(ENQUEUED[SONG], 1, 1)]
    assert not {"SetAVTransportURI", "Seek", "Play"} & set(_actions(zone))


def test_end_appends_in_order_and_neither_clears_nor_plays():
    zone = _spotify_zone(queue="AB")
    soco_library.play_spotify(zone, COORD, [MIX, ALBUM, SONG], "end")
    assert zone.queue == ["A", "B", "M1", "M2", "A1", "S"]
    assert _adds(zone) == [(ENQUEUED[u], 0, 0) for u in (MIX, ALBUM, SONG)]
    assert _actions(zone) == ["AddURIToQueue"] * 3


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
@pytest.mark.parametrize(
    "uris",
    [
        [],
        ["spotify:episode:EXAMPLEEPISODE"],  # a podcast episode
        ["spotify:show:EXAMPLESHOW"],
        ["spotify:artist:EXAMPLEARTIST"],
        ["https://open.spotify.com/playlist/EXAMPLEMIX"],
        ["https://tidal.com/browse/album/157273956"],
        ["spotify:track:"],
        ["spotify:track:EXAMPLE TRACK"],
        [SONG, "spotify:episode:EXAMPLEEPISODE"],  # one such URI stops them all
    ],
)
def test_what_is_not_a_spotify_track_album_or_playlist_is_not_supported_and_sends_nothing(
    uris, mode
):
    zone = _spotify_zone(queue="AB")
    with pytest.raises(NotSupported) as exc:
        soco_library.play_spotify(zone, COORD, uris, mode)
    assert zone.sent == [] and zone.queue == ["A", "B"]
    assert not any(uri in str(exc.value) for uri in uris if uri)  # a playlist's id is private


def test_an_unknown_play_mode_sends_nothing():
    zone = _spotify_zone(queue="AB")
    with pytest.raises(ValueError):
        soco_library.play_spotify(zone, COORD, [SONG], "shuffle")
    assert zone.sent == []


READS_AND_ADDS = {"GetMediaInfo", "GetPositionInfo", "AddURIToQueue"}


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
@pytest.mark.parametrize(
    ("uris", "refused"),
    [([SONG], [SONG]), ([MIX, SONG], [MIX, SONG])],
    ids=["one", "all-of-several"],
)
def test_uris_the_speaker_all_refuses_are_not_supported_and_the_queue_is_untouched(
    uris, refused, mode, caplog
):
    zone = _spotify_zone(queue="AB")
    zone.source, zone.track_number = QUEUE_SOURCE, 1
    zone.refuse = {ENQUEUED[u] for u in refused}
    with caplog.at_level(logging.INFO), pytest.raises(NotSupported) as exc:
        soco_library.play_spotify(zone, COORD, uris, mode)
    assert zone.queue == ["A", "B"]
    assert "EXAMPLE" not in str(exc.value) and "EXAMPLE" not in caplog.text  # no URI told
    assert set(_actions(zone)) <= READS_AND_ADDS  # nothing was added, so nothing to take back
    # One URI is refused outright; of several, each is skipped in turn until none is left.
    skipped = [f"skipped Spotify item {n} of 2: the speaker did not add it" for n in (1, 2)]
    assert sorted(_skips(caplog)) == ([] if len(uris) == 1 else skipped)


@pytest.mark.parametrize(
    ("mode", "order"),
    [
        ("replace", ["M1", "M2", "A1"]),
        ("next", ["A", "M1", "M2", "A1", "B"]),
        ("end", ["A", "B", "M1", "M2", "A1"]),
    ],
)
def test_of_several_uris_one_the_speaker_refuses_is_skipped_and_logged(mode, order, caplog):
    zone = _spotify_zone(queue="AB")
    zone.source, zone.track_number = QUEUE_SOURCE, 1
    zone.refuse = {ENQUEUED[SONG]}
    with caplog.at_level(logging.INFO):
        assert soco_library.play_spotify(zone, COORD, [MIX, SONG, ALBUM], mode) == 2
    assert zone.queue == order
    assert _skips(caplog) == ["skipped Spotify item 2 of 3: the speaker did not add it"]
    if mode == "replace":
        assert zone.sent[-4:] == [_remove_range(1, 2), *PLAY_QUEUE]
    else:
        assert set(_actions(zone)) <= READS_AND_ADDS


# Where each mode puts what it adds to the queue AB, with entry A playing (1-based).
ADDED_AT = {"replace": 3, "next": 2, "end": 3}


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
def test_a_failed_add_takes_back_what_the_speaker_added_in_one_call(mode):
    zone = _spotify_zone(queue="AB")
    zone.source, zone.track_number = QUEUE_SOURCE, 1
    zone.add_reply = {}  # each URI went in, but no reply says where
    with pytest.raises(NotSupported):
        soco_library.play_spotify(zone, COORD, [MIX, SONG], mode)
    assert zone.queue == ["A", "B"]
    assert [a for a in _actions(zone) if not a.startswith("Get")] == [
        "AddURIToQueue",
        "AddURIToQueue",
        "RemoveTrackRangeFromQueue",
    ]
    assert zone.sent[-1] == _remove_range(ADDED_AT[mode], 3)


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
@pytest.mark.parametrize(
    "reply",
    [True, {}, {"FirstTrackNumberEnqueued": ""}, {"FirstTrackNumberEnqueued": "0"}],
    ids=["no-arguments", "no-number", "empty", "zero"],  # True: SoCo's reply without arguments
)
def test_an_add_answered_without_where_it_went_is_not_supported_and_taken_back(reply, mode):
    zone = _spotify_zone(queue="AB")
    zone.source, zone.track_number = QUEUE_SOURCE, 1
    zone.add_reply = reply
    with pytest.raises(NotSupported) as exc:
        soco_library.play_spotify(zone, COORD, [SONG], mode)
    assert zone.queue == ["A", "B"]
    assert zone.sent[-1] == _remove_range(ADDED_AT[mode], 1)
    assert not {"SetAVTransportURI", "Seek", "Play"} & set(_actions(zone))
    assert "EXAMPLE" not in str(exc.value)


def test_an_add_gives_the_speaker_longer_to_answer_but_not_to_connect(monkeypatch):
    monkeypatch.setattr(soco.config, "REQUEST_TIMEOUT", 3)
    zone = _spotify_zone()
    soco_library.play_spotify(zone, COORD, [MIX, SONG], "end")
    timeout = (3, soco_library.ADD_TIMEOUT)
    assert zone.options == [("AddURIToQueue", {"timeout": timeout})] * 2
    assert soco_library.ADD_TIMEOUT == 120  # a long playlist on a busy speaker takes a while


@pytest.mark.parametrize(
    ("queue", "uris", "mode", "start", "count"),
    [("XY", [SONG], "replace", 1, 2), ("", [SONG], "end", 1, 1)],
    ids=["replace-removes-the-old-queue", "a-failed-add-is-taken-back"],
)
def test_a_range_removal_gives_the_speaker_as_long_to_answer(
    monkeypatch, queue, uris, mode, start, count
):
    # Removing a long queue in one action takes the speaker a while too.
    monkeypatch.setattr(soco.config, "REQUEST_TIMEOUT", 3)
    zone = _spotify_zone(queue=queue)
    if mode == "end":
        zone.add_reply = {}  # it went in, but no reply says where: taken back
    try:
        soco_library.play_spotify(zone, COORD, uris, mode)
    except NotSupported:
        pass
    assert _remove_range(start, count) in zone.sent
    timeout = (3, soco_library.ADD_TIMEOUT)
    assert ("RemoveTrackRangeFromQueue", {"timeout": timeout}) in zone.options


def test_remove_range_gives_the_speaker_as_long_to_answer(monkeypatch):
    monkeypatch.setattr(soco.config, "REQUEST_TIMEOUT", 3)
    zone = _spotify_zone(queue="ABCD")
    soco_library.remove_range(zone, 2, 2)
    assert zone.queue == ["A", "D"]
    assert zone.options == [("RemoveTrackRangeFromQueue", {"timeout": (3, 120)})]


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
def test_an_add_the_speaker_took_but_has_not_answered_is_still_going_on(mode):
    # It accepted the connection and is still adding (a long playlist): the hub neither takes
    # anything back nor plays, as the speaker may yet add it.
    zone = _spotify_zone(queue="AB")
    zone.source, zone.track_number = QUEUE_SOURCE, 1
    zone.fail["AddURIToQueue"] = ReadTimeout("read timed out")
    with pytest.raises(soco_library.QueueStillChanging) as exc:
        soco_library.play_spotify(zone, COORD, [MIX, SONG], mode)
    assert isinstance(exc.value.__cause__, ReadTimeout)
    assert [a for a in _actions(zone) if not a.startswith("Get")] == ["AddURIToQueue"]


def test_a_removal_the_speaker_took_but_has_not_answered_is_still_going_on():
    zone = _spotify_zone(queue="XY")
    zone.fail["RemoveTrackRangeFromQueue"] = ReadTimeout("read timed out")
    with pytest.raises(soco_library.QueueStillChanging):
        soco_library.play_spotify(zone, COORD, [SONG], "replace")
    assert _actions(zone)[-1] == "RemoveTrackRangeFromQueue"  # and nothing played


@pytest.mark.parametrize("action", ["AddURIToQueue", "RemoveTrackRangeFromQueue"])
def test_a_speaker_that_does_not_take_the_connection_is_a_network_error_as_ever(action):
    zone = _spotify_zone(queue="XY")
    zone.fail[action] = ConnectTimeout("connect timed out")
    with pytest.raises(ConnectTimeout):
        soco_library.play_spotify(zone, COORD, [SONG], "replace")
