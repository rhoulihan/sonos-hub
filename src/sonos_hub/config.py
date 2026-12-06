import ipaddress

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SUBNET_PREFIX = 22  # a /22 is 1022 hosts: a fallback scan of 64 probes at a time takes ~8 s


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SONOS_HUB_", env_file=".env", extra="ignore")

    port: int = 8080
    subnet: str = "192.168.1.0/24"
    db_path: str = "/data/hub.db"
    fake: bool = False
    event_port: int = 1401
    static_dir: str = "web/dist"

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
