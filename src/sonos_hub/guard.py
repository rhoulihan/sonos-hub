"""The Host and Origin checks that keep other web pages from driving the hub.

The hub is LAN-only and has no login, so any page a LAN browser opens could otherwise send it
commands, or read its state by rebinding its own DNS name to the hub's address.
"""

import ipaddress
from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

_UNCHECKED_METHODS = ("GET", "HEAD")  # reads: without CORS headers a foreign page can't see them
_DEFAULT_PORTS = {"http": 80, "ws": 80, "https": 443, "wss": 443}
_POLICY_VIOLATION = 1008

type _HostPort = tuple[str | None, int | None]


class HostOriginGuard:
    """ASGI middleware for every HTTP request and WebSocket handshake.

    Host: an IP literal (v4 or v6), `localhost` or one of `allowed_hosts`, on any port; else 400
    {"error": "bad_host"}. That stops DNS rebinding: the attacker's name is not the hub's.

    Origin, on WebSocket handshakes, every request but GET and HEAD, and every request to one of
    `origin_checked_paths` (reads that make the hub fetch from the network): when there is one, it
    must name the same host and port as Host; else 403 {"error": "forbidden_origin"}. Requests
    without an Origin (curl, scripts) pass. A refused WebSocket is closed with 1008 before it is
    accepted.
    """

    def __init__(
        self,
        app: ASGIApp,
        allowed_hosts: Iterable[str] = (),
        origin_checked_paths: Iterable[str] = (),
    ) -> None:
        self._app = app
        self._names = {"localhost", *(name.lower() for name in allowed_hosts)}
        self._checked_paths = frozenset(origin_checked_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = _host_port(headers.get("host", ""), scope["scheme"])
        if not self._known(host[0]):
            error, status = "bad_host", 400
        elif self._checks_origin(scope) and _origin(headers) not in (None, host):
            error, status = "forbidden_origin", 403
        else:
            await self._app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await WebSocketClose(_POLICY_VIOLATION)(scope, receive, send)
        else:
            await JSONResponse({"error": error}, status_code=status)(scope, receive, send)

    def _known(self, hostname: str | None) -> bool:
        return answers_to(hostname, self._names)

    def _checks_origin(self, scope: Scope) -> bool:
        return (
            scope["type"] == "websocket"
            or scope["method"] not in _UNCHECKED_METHODS
            or scope["path"] in self._checked_paths
        )


def answers_to(hostname: str | None, names: Iterable[str]) -> bool:
    """Whether the hub answers to a request for `hostname` (lowercased): an IP literal, or
    `localhost` or one of `names`."""
    if not hostname:
        return False
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return hostname in {"localhost", *names}
    return True


def _origin(headers: Headers) -> _HostPort | None:
    """The Origin's host and port; None without an Origin. An opaque one ("null") is (None, None)."""
    origin = headers.get("origin")
    if origin is None:
        return None
    try:
        url = urlsplit(origin)
        return url.hostname, url.port or _DEFAULT_PORTS.get(url.scheme)
    except ValueError:  # a port that is not a number
        return None, None


def _host_port(host: str, scheme: str) -> _HostPort:
    """A Host header's lowercased host name (IPv6 without brackets) and port."""
    try:
        url = urlsplit(f"//{host}")
        return url.hostname, url.port or _DEFAULT_PORTS.get(scheme)
    except ValueError:
        return None, None
