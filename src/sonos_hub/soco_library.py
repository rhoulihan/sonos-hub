"""Sonos Favorites, the queue and playing a URI, as functions of a group coordinator's SoCo.

Every UPnP action goes out with its explicit argument list. SoCo's own play_uri(), add_to_queue(),
play_from_queue() and the queue edits first check is_coordinator, which polls the topology with an
argument-less call, and that fetches a service description with a fixed 10 s timeout. The gateway
already sends these to the coordinator, so the check buys nothing.
"""

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from xml.sax.saxutils import escape

from requests.exceptions import ReadTimeout
from soco import SoCo, config
from soco.data_structures import DidlContainer, DidlFavorite, DidlObject
from soco.data_structures_entry import from_didl_string
from soco.exceptions import DIDLMetadataError, SoCoUPnPException
from soco.plugins.sharelink import ShareLinkPlugin

from sonos_hub.gateway import NotSupported, PlayMode, UnknownItem, check_spotify
from sonos_hub.model import Favorite, QueueItem

_LOG = logging.getLogger(__name__)

QUEUE_PAGE = 100  # queue entries per Browse
QUEUE_LIMIT = 1000  # entries listed at most; a longer queue is listed up to here
FAVORITES_LIMIT = 1000  # favorites read, in one Browse
# Seconds a speaker may take to answer an add of a music service's playlist or album, which it
# first fetches from the service, or a removal of a range of a long queue (a 50-track playlist
# took one S1 speaker 4 s). Connecting gets REQUEST_TIMEOUT, so an unplugged speaker fails as fast
# as ever. One that took the request but hasn't answered by then raises QueueStillChanging.
ADD_TIMEOUT = 120

_INSTANCE = ("InstanceID", 0)
_PLAY_ARGS = [_INSTANCE, ("Speed", 1)]  # what SoCo's play() sends
# UPnP's H+:MM:SS[.F+], as positions, track lengths and the sleep timer's time left come.
_HMS = re.compile(r"(\d+):([0-5]\d):([0-5]\d)(?:\.\d+)?", re.ASCII)


def parse_hms(text: object) -> int | None:
    """Whole seconds of a speaker's "H:MM:SS"; None for "", "NOT_IMPLEMENTED" or anything else."""
    match = _HMS.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        return None
    hours, minutes, seconds = (int(part) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


class QueueStillChanging(Exception):
    """A speaker took an add to its queue, or a removal from it, but hadn't answered within
    ADD_TIMEOUT: it may still be making it. It answered the connection, so it is not down."""


@contextmanager
def _slow_queue_change() -> Iterator[None]:
    """A read timeout (the speaker took the request but sent no answer in time) as
    QueueStillChanging; a failure to connect stays the network error it is."""
    try:
        yield
    except ReadTimeout as e:
        raise QueueStillChanging("the speaker is still changing its queue") from e


# The metadata SoCo's play_uri() sends with a title: Sonos shows the URI as a radio station of
# that name (TuneIn's service descriptor).
_TITLED_DIDL = (
    '<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
    'xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" '
    'xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">'
    '<item id="R:0/0/0" parentID="R:0/0" restricted="true">'
    "<dc:title>{title}</dc:title><upnp:class>"
    "object.item.audioItem.audioBroadcast</upnp:class><desc "
    'id="cdudn" nameSpace="urn:schemas-rinconnetworks-com:'
    'metadata-1-0/">SA_RINCON65031_</desc></item></DIDL-Lite>'
)


# -- favorites ---------------------------------------------------------------------------------


def favorites(zone: SoCo) -> list[Favorite]:
    """The household's Sonos Favorites (FV:2) that can be played, with absolute art URLs.

    One without a resource is left out: a service shortcut, which the Sonos app opens as a folder.
    """
    return [
        Favorite(f.item_id, f.title, getattr(f, "album_art_uri", None) or None)
        for f in sonos_favorites(zone)
        if f.resources
    ]


def play_favorite(zone: SoCo, coordinator_uuid: str, favorite_id: str) -> None:
    """Play a favorite on the group. UnknownItem if no favorite has that id, NotSupported if it
    has no resource to play.

    A playlist or album (any container) is added to the end of the queue and the queue played
    from its first track; anything else (a radio station, a stream, a single track) becomes the
    group's source, with the favorite's own metadata.
    """
    favorite = next((f for f in sonos_favorites(zone) if f.item_id == favorite_id), None)
    if favorite is None:
        raise UnknownItem(favorite_id)
    if not favorite.resources:
        raise NotSupported(f"favorite {favorite_id} has nothing to play")
    uri = favorite.resources[0].uri
    meta = getattr(favorite, "resource_meta_data", None) or ""
    if _is_container(favorite):
        reply = zone.avTransport.AddURIToQueue(
            [
                _INSTANCE,
                ("EnqueuedURI", uri),
                ("EnqueuedURIMetaData", meta),
                ("DesiredFirstTrackNumberEnqueued", 0),  # at the end
                ("EnqueueAsNext", 0),
            ]
        )
        _play_queue_at(zone, coordinator_uuid, int(reply["FirstTrackNumberEnqueued"]))
    else:
        _set_source(zone, uri, meta)
        _play(zone)


def sonos_favorites(zone: SoCo) -> list[DidlFavorite]:
    """The household's Sonos Favorites (FV:2) as SoCo reads them, whether they can be played or
    not."""
    return list(
        zone.music_library.get_sonos_favorites(max_items=FAVORITES_LIMIT, full_album_art_uri=True)
    )


def _is_container(favorite: DidlFavorite) -> bool:
    """Whether the favorite's metadata (its resMD) names a container; without any, it is not."""
    try:
        return isinstance(favorite.reference, DidlContainer)
    except DIDLMetadataError:
        return False


# -- playing a URI -----------------------------------------------------------------------------


def play_uri(zone: SoCo, uri: str, title: str, radio: bool) -> None:
    """Play `uri`, shown as a radio station named `title`, as SoCo's play_uri(uri, title=title).

    With `radio`, it is sent as radio_source sends it.
    """
    radio_uri, meta = radio_source(uri, title)
    _set_source(zone, radio_uri if radio else uri, meta)
    _play(zone)


def radio_source(uri: str, title: str) -> tuple[str, str]:
    """A radio stream's URI and metadata, as play_uri sends them with `radio`, shown as a station
    named `title`. An http stream goes as x-rincon-mp3radio://<host/path>, as SoCo's force_radio
    sends it; an https one as x-rincon-mp3radio://https://<host/path>, its scheme kept. An S1
    speaker refuses a bare https:// URI (UPnP 714) and plays that form, AAC or MP3 (checked
    live on S1 57.23, 2026-12-07); force_radio's form would drop the https."""
    if uri.startswith("https://"):
        uri = f"{_MP3RADIO}{uri}"
    elif (colon := uri.find(":")) > 0:
        uri = f"x-rincon-mp3radio{uri[colon:]}"
    return uri, _TITLED_DIDL.format(title=escape(title)) if title else ""


def stream_url(uri: str) -> str | None:
    """The http:// or https:// URL of the radio stream a speaker plays as `uri`, as radio_source
    sends one (or as earlier hubs did: an https URL bare); None if `uri` is no such stream."""
    if uri.startswith(f"{_MP3RADIO}https://"):
        return uri.removeprefix(_MP3RADIO)
    if uri.startswith(_MP3RADIO):
        return "http://" + uri.removeprefix(_MP3RADIO)
    return uri if uri.startswith(("http://", "https://")) else None


_MP3RADIO = "x-rincon-mp3radio://"


def _set_source(zone: SoCo, uri: str, meta: str = "") -> None:
    zone.avTransport.SetAVTransportURI(
        [_INSTANCE, ("CurrentURI", uri), ("CurrentURIMetaData", meta)]
    )


def _play(zone: SoCo) -> None:
    zone.avTransport.Play(_PLAY_ARGS)


# -- the queue ---------------------------------------------------------------------------------


def queue(zone: SoCo) -> list[QueueItem]:
    """The group's queue, page by page, up to QUEUE_LIMIT entries."""
    items: list[DidlObject] = []
    while len(items) < QUEUE_LIMIT:
        reply = _browse_queue(zone, len(items), min(QUEUE_PAGE, QUEUE_LIMIT - len(items)))
        page = from_didl_string(reply["Result"]) if reply["Result"] else []
        items += page
        if not page or len(items) >= int(reply["TotalMatches"]):
            break
    return [
        QueueItem(
            index,
            item.title,
            getattr(item, "creator", None) or None,
            _art(zone, item),
            _duration(item),
        )
        for index, item in enumerate(items)
    ]


def play_from_queue(zone: SoCo, coordinator_uuid: str, index: int) -> None:
    _check_indexes(zone, index)
    _play_queue_at(zone, coordinator_uuid, index + 1)


def remove_from_queue(zone: SoCo, index: int) -> None:
    _check_indexes(zone, index)
    zone.avTransport.RemoveTrackFromQueue(
        [_INSTANCE, ("ObjectID", f"Q:0/{index + 1}"), ("UpdateID", 0)]
    )


def move_in_queue(zone: SoCo, index: int, new_index: int) -> None:
    """Move entry `index` so that it ends up at `new_index`, as in a Python list."""
    _check_indexes(zone, index, new_index)
    if index == new_index:
        return
    # Sonos inserts before an entry of the queue as it was before the move (SoCo does the same).
    insert_before = new_index + 1 if new_index > index else new_index
    zone.avTransport.ReorderTracksInQueue(
        [
            _INSTANCE,
            ("StartingIndex", index + 1),
            ("NumberOfTracks", 1),
            ("InsertBefore", insert_before + 1),
            ("UpdateID", 0),
        ]
    )


def clear_queue(zone: SoCo) -> None:
    zone.avTransport.RemoveAllTracksFromQueue([_INSTANCE])


def remove_range(zone: SoCo, start: int, count: int) -> None:
    """Remove `count` entries from entry `start` (1-based) on, in one action, with ADD_TIMEOUT
    to answer: QueueStillChanging if it doesn't."""
    with _slow_queue_change():
        zone.avTransport.RemoveTrackRangeFromQueue(
            [_INSTANCE, ("UpdateID", 0), ("StartingIndex", start), ("NumberOfTracks", count)],
            timeout=(config.REQUEST_TIMEOUT, ADD_TIMEOUT),
        )


def _play_queue_at(zone: SoCo, coordinator_uuid: str, track_number: int) -> None:
    """Make the queue the source and play it from `track_number` (1-based)."""
    _set_source(zone, f"x-rincon-queue:{coordinator_uuid}#0")
    zone.avTransport.Seek([_INSTANCE, ("Unit", "TRACK_NR"), ("Target", track_number)])
    _play(zone)


def _check_indexes(zone: SoCo, *indexes: int) -> None:
    """UnknownItem unless every index addresses an entry of the queue."""
    length = _queue_length(zone)
    for index in indexes:
        if not 0 <= index < length:
            raise UnknownItem(index)


def _queue_length(zone: SoCo) -> int:
    return int(_browse_queue(zone, 0, 1)["TotalMatches"])


def _browse_queue(zone: SoCo, start: int, count: int) -> dict:
    return zone.contentDirectory.Browse(
        [
            ("ObjectID", "Q:0"),
            ("BrowseFlag", "BrowseDirectChildren"),
            ("Filter", "*"),
            ("StartingIndex", start),
            ("RequestedCount", count),
            ("SortCriteria", ""),
        ]
    )


def _art(zone: SoCo, item: DidlObject) -> str | None:
    url = getattr(item, "album_art_uri", None)
    return zone.music_library.build_album_art_full_uri(url) if url else None


def _duration(item: DidlObject) -> int | None:
    """An entry's length, from its first resource; None without one, or of none (a stream)."""
    resources = getattr(item, "resources", None)
    return (parse_hms(resources[0].duration) or None) if resources else None


# -- Spotify -----------------------------------------------------------------------------------


def play_spotify(zone: SoCo, coordinator_uuid: str, uris: list[str], mode: PlayMode) -> int:
    """SonosGateway.play_spotify, with Sonos's ShareLink adding each URI to the queue; the number
    of URIs that went in.

    `replace` appends the URIs after the old queue, and only once one is in removes the old
    entries (in one action) and plays from the top. `next` inserts each at the same place, the
    last first, so they keep their order. If none goes in, whatever the speaker added after all
    (an add answered without where it went) is taken back by the queue's growth, in one action,
    so the queue is left as it was.

    An add or removal the speaker took but hasn't answered within ADD_TIMEOUT raises
    QueueStillChanging at once: nothing is taken back and nothing played, as the speaker may yet
    finish it (a `replace` then leaves the old queue, with what was added after it).
    """
    check_spotify(uris, mode)
    share = ShareLinkPlugin(zone)
    old = _queue_length(zone)
    position = _next_position(zone) if mode == "next" else 0
    try:
        added = _add_each(share, uris, position, as_next=mode == "next")
    except NotSupported:
        if (grown := _queue_length(zone) - old) > 0:
            remove_range(zone, position or old + 1, grown)
        raise
    if mode == "replace":
        if old:
            remove_range(zone, 1, old)
        _play_queue_at(zone, coordinator_uuid, 1)
    return added


def _add_each(share: ShareLinkPlugin, uris: list[str], position: int, as_next: bool) -> int:
    """Add `uris` at queue position `position` (1-based; 0 is the end), keeping their order: at a
    position, the last goes in first; the number added.

    One URI the speaker won't add raises NotSupported. Of several, one it won't add is skipped,
    logged by its number in `uris`; NotSupported if none is added.
    """
    numbered = list(enumerate(uris, 1))
    added = 0
    for number, uri in reversed(numbered) if position else numbered:
        try:
            _add_share_link(share, uri, position, as_next)
        except NotSupported:
            if len(uris) == 1:
                raise
            _LOG.info(
                "skipped Spotify item %d of %d: the speaker did not add it", number, len(uris)
            )
        else:
            added += 1
    if not added:
        raise NotSupported(f"the speaker added none of {len(uris)} Spotify items")
    return added


def _add_share_link(share: ShareLinkPlugin, uri: str, position: int, as_next: bool) -> int:
    """Add `uri` at queue position `position` (1-based; 0 is the end) and return the position
    its first track went to. An error names the URI's kind only: a playlist's id is private."""
    kind = uri.split(":")[1]  # check_spotify has passed it: spotify:<kind>:<id>
    try:
        with _slow_queue_change():
            first = share.add_share_link_to_queue(
                uri,
                position=position,
                as_next=as_next,
                timeout=(config.REQUEST_TIMEOUT, ADD_TIMEOUT),
            )
    except SoCoUPnPException as e:
        raise NotSupported(f"the speaker refused a Spotify {kind}") from e
    # ShareLink reads FirstTrackNumberEnqueued as int(reply[...]): a reply without one (SoCo's
    # True for no arguments, or no or an empty value) fails there.
    except (TypeError, KeyError, ValueError) as e:
        raise NotSupported(f"the speaker did not say where a Spotify {kind} went") from e
    if first < 1:
        raise NotSupported(f"the speaker did not say where a Spotify {kind} went")
    return first


def _next_position(zone: SoCo) -> int:
    """Where `next` inserts (1-based): after the current track while the queue is the source,
    else at the front of the queue."""
    source = zone.avTransport.GetMediaInfo([_INSTANCE])["CurrentURI"]
    if not source.startswith("x-rincon-queue:"):
        return 1
    # What SoCo's get_current_track_info() sends.
    track = zone.avTransport.GetPositionInfo([_INSTANCE, ("Channel", "Master")])["Track"]
    return int(track) + 1
