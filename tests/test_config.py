import pytest
from pydantic import ValidationError

from sonos_hub.config import Settings


@pytest.mark.parametrize("subnet", ["192.168.1.0/24", "192.168.0.0/22", "10.0.0.7/32"])
def test_subnet_accepts_a_lan_sized_ipv4_network(subnet):
    assert Settings(_env_file=None, subnet=subnet).subnet == subnet


@pytest.mark.parametrize(
    ("subnet", "message"),
    [
        ("10.0.0.0/8", "too large"),
        ("192.168.0.0/21", "too large"),
        ("not-a-subnet", "IPv4 network"),
        ("192.168.1.300/24", "IPv4 network"),
        ("fd00::/64", "IPv4 network"),
    ],
)
def test_subnet_rejects_what_cannot_be_scanned(subnet, message):
    with pytest.raises(ValidationError, match=message):
        Settings(_env_file=None, subnet=subnet)


def test_subnet_from_the_environment_is_validated_at_startup(monkeypatch):
    monkeypatch.setenv("SONOS_HUB_SUBNET", "10.0.0.0/16")
    with pytest.raises(ValidationError, match="/22"):
        Settings(_env_file=None)


def test_allowed_hosts_are_a_comma_separated_list(monkeypatch):
    assert Settings(_env_file=None).allowed_hosts == ()
    monkeypatch.setenv("SONOS_HUB_ALLOWED_HOSTS", " hub.local, Sonos.LAN ,")
    assert Settings(_env_file=None).allowed_hosts == ("hub.local", "sonos.lan")


def test_log_level_defaults_to_info_and_is_checked(monkeypatch):
    assert Settings(_env_file=None).log_level == "INFO"
    monkeypatch.setenv("SONOS_HUB_LOG_LEVEL", "debug")
    assert Settings(_env_file=None).log_level == "DEBUG"
    monkeypatch.setenv("SONOS_HUB_LOG_LEVEL", "loud")
    with pytest.raises(ValidationError, match="log level"):
        Settings(_env_file=None)


def test_spotify_client_id_defaults_to_empty_and_comes_from_the_environment(monkeypatch):
    assert Settings(_env_file=None).spotify_client_id == ""
    monkeypatch.setenv("SONOS_HUB_SPOTIFY_CLIENT_ID", "example-client-id")
    assert Settings(_env_file=None).spotify_client_id == "example-client-id"


def test_bind_defaults_to_every_address_and_must_be_an_ip(monkeypatch):
    # Behind Caddy the hub listens on 127.0.0.1 only: Caddy is then the one way in.
    assert Settings(_env_file=None).bind == "0.0.0.0"
    monkeypatch.setenv("SONOS_HUB_BIND", " 127.0.0.1 ")
    assert Settings(_env_file=None).bind == "127.0.0.1"
    monkeypatch.setenv("SONOS_HUB_BIND", "::1")
    assert Settings(_env_file=None).bind == "::1"
    monkeypatch.setenv("SONOS_HUB_BIND", "hub.local")
    with pytest.raises(ValidationError, match="IP address"):
        Settings(_env_file=None)


def test_secure_url_is_an_https_origin_or_none(monkeypatch):
    assert Settings(_env_file=None).secure_url is None
    monkeypatch.setenv("SONOS_HUB_SECURE_URL", "  ")
    assert Settings(_env_file=None).secure_url is None
    monkeypatch.setenv("SONOS_HUB_SECURE_URL", " https://Sonos.Home.Example.com/ ")
    assert Settings(_env_file=None).secure_url == "https://sonos.home.example.com"
    monkeypatch.setenv("SONOS_HUB_SECURE_URL", "https://sonos.home.example.com:8443")
    assert Settings(_env_file=None).secure_url == "https://sonos.home.example.com:8443"
    monkeypatch.setenv("SONOS_HUB_SECURE_URL", "https://[fd00::10]/")
    assert Settings(_env_file=None).secure_url == "https://[fd00::10]"


@pytest.mark.parametrize(
    "url",
    [
        "http://sonos.home.example.com",  # not secure: no use for installing
        "sonos.home.example.com",
        "https://",
        "https://sonos.home.example.com/app",  # the app is served at /
        "https://sonos.home.example.com/?x=1",
        "https://sonos.home.example.com/#/settings",
        "https://user@sonos.home.example.com",
        "https://sonos.home.example.com:port",
    ],
)
def test_secure_url_refuses_what_is_not_an_https_origin(monkeypatch, url):
    monkeypatch.setenv("SONOS_HUB_SECURE_URL", url)
    with pytest.raises(ValidationError, match="https://"):
        Settings(_env_file=None)
