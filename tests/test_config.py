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
