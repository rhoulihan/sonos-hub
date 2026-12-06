"""On-demand speaker discovery: SoCo multicast first, then a port-1400 scan of the subnet."""

import ipaddress
import logging
import socket
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from http.client import HTTPException

import soco
from soco.exceptions import SoCoException

_LOG = logging.getLogger(__name__)

SONOS_PORT = 1400
_SCAN_WORKERS = 64
_MULTICAST_TIMEOUT = 2.0  # seconds; speakers answer SSDP within MX=1 s
_HTTP_TIMEOUT = 3.0  # seconds to fetch the description once the port is known to be open
_MAX_DESCRIPTION_BYTES = 64 * 1024  # a real description is ~9 KB
_NS = {"d": "urn:schemas-upnp-org:device-1-0"}
# Speakers are on the LAN: an http_proxy from the environment must not capture these requests.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


@dataclass(frozen=True)
class SpeakerInfo:
    uuid: str  # e.g. RINCON_000E58A1B2C301400
    ip: str
    name: str  # room name
    model: str  # e.g. "Sonos Play:3"


def parse_device_description(xml: str | bytes, ip: str) -> SpeakerInfo:
    """Read UDN, roomName and modelName from a speaker's top-level device element.

    Raises ValueError if the document is not XML or lacks any of the three fields.
    """
    try:
        device = ET.fromstring(xml).find("d:device", _NS)
    except ET.ParseError as e:
        raise ValueError(f"{ip}: device description is not XML: {e}") from e
    if device is None:
        raise ValueError(f"{ip}: device description has no device element")
    fields = {
        tag: device.findtext(f"d:{tag}", "", _NS).strip()
        for tag in ("UDN", "roomName", "modelName")
    }
    missing = [tag for tag, value in fields.items() if not value]
    if missing:
        raise ValueError(f"{ip}: device description lacks {', '.join(missing)}")
    uuid = fields["UDN"].removeprefix("uuid:")
    return SpeakerInfo(uuid, ip, fields["roomName"], fields["modelName"])


def probe_ip(ip: str, timeout: float = 0.5) -> SpeakerInfo | None:
    """The Sonos speaker at `ip`, or None if nothing Sonos answers on port 1400.

    A TCP connect bounded by `timeout` rules out empty addresses quickly; only then is the
    device description fetched and parsed.
    """
    try:
        with socket.create_connection((ip, SONOS_PORT), timeout=timeout):
            pass
        url = f"http://{ip}:{SONOS_PORT}/xml/device_description.xml"
        with _DIRECT.open(url, timeout=_HTTP_TIMEOUT) as resp:
            body = resp.read(_MAX_DESCRIPTION_BYTES)
        return parse_device_description(body, ip)
    except (OSError, HTTPException, ValueError):
        return None


def soco_multicast() -> list[SpeakerInfo]:
    """Speakers found by SSDP multicast (including stereo-pair members), or [] if none answer."""
    try:
        zones = soco.discover(timeout=_MULTICAST_TIMEOUT, include_invisible=True) or set()
        ips = sorted({z.ip_address for z in zones}, key=ipaddress.ip_address)
    except (OSError, SoCoException):  # network or UPnP failure: discover() scans instead
        _LOG.warning("multicast discovery failed", exc_info=True)
        return []
    return _probe_all(ips, probe_ip)


def discover(
    subnet: str,
    multicast: Callable[[], list[SpeakerInfo]] = soco_multicast,
    probe: Callable[[str], SpeakerInfo | None] = probe_ip,
    timeout: float = 0.5,
) -> list[SpeakerInfo]:
    """Every speaker found, deduplicated by UUID (first sighting wins).

    Multicast first; if it finds nothing, every host in `subnet` is probed concurrently.
    `timeout` is the per-host connect timeout of the default probe.
    """
    found = multicast()
    if not found:
        if probe is probe_ip:
            probe = partial(probe_ip, timeout=timeout)
        hosts = (str(h) for h in ipaddress.ip_network(subnet, strict=False).hosts())
        found = _probe_all(hosts, probe)
    unique: dict[str, SpeakerInfo] = {}
    for info in found:
        unique.setdefault(info.uuid, info)
    return list(unique.values())


def _probe_all(ips: Iterable[str], probe: Callable[[str], SpeakerInfo | None]) -> list[SpeakerInfo]:
    """Probe concurrently; results keep the order of `ips`."""
    with ThreadPoolExecutor(max_workers=_SCAN_WORKERS) as pool:
        return [info for info in pool.map(probe, ips) if info is not None]
