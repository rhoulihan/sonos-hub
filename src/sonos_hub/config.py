import ipaddress
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

MIN_SUBNET_PREFIX = 22  # a /22 is 1022 hosts: a fallback scan of 64 probes at a time takes ~8 s


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SONOS_HUB_", env_file=".env", extra="ignore")

    port: int = 8080
    subnet: str = "192.168.1.0/24"
    db_path: str = "/data/hub.db"
    fake: bool = False
    event_port: int = 1401
    static_dir: str = "web/dist"
    # Host names the hub answers to besides IP addresses and localhost, e.g. hub.local; from a
    # comma-separated SONOS_HUB_ALLOWED_HOSTS.
    allowed_hosts: Annotated[tuple[str, ...], NoDecode] = ()
    log_level: str = "INFO"
    # The Client ID of the owner's Spotify developer app (PKCE: no secret). Empty: Spotify is off.
    spotify_client_id: str = ""

    @field_validator("log_level")
    @classmethod
    def _known_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            raise ValueError(f"must be a log level like INFO or DEBUG, got {value!r}")
        return level

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def _comma_separated(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(name.strip().lower() for name in value.split(",") if name.strip())
        return value

    @field_validator("subnet")
    @classmethod
    def _scannable_subnet(cls, value: str) -> str:
        """Discovery may probe every host in the subnet, so it must be IPv4 and LAN-sized."""
        try:
            network = ipaddress.IPv4Network(value, strict=False)
        except ValueError as e:
            raise ValueError(f"must be an IPv4 network like 192.168.1.0/24, got {value!r}") from e
        if network.prefixlen < MIN_SUBNET_PREFIX:
            raise ValueError(
                f"{value} is too large to scan; use a /{MIN_SUBNET_PREFIX} or smaller network"
            )
        return value
