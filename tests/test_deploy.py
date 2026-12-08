"""The deployment files: HTTPS through Caddy (caddy/), compose's second service, and the
Cloudflare token kept out of git and out of the images."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
CADDY = ROOT / "caddy"


def _lines(name: str) -> list[str]:
    return [line.strip() for line in (ROOT / name).read_text().splitlines()]


@pytest.mark.parametrize("name", [".gitignore", ".dockerignore"])
def test_the_secrets_folder_stays_out_of_git_and_the_images(name):
    # secrets/caddy.env holds the Cloudflare token, on the hub machine only.
    assert "secrets/" in _lines(name)


def test_the_deploy_command_never_copies_secrets():
    readme = (ROOT / "README.md").read_text()
    [rsync] = re.findall(r"^rsync -a .*?\$HUB_SSH:~/sonos-hub/$", readme, re.MULTILINE | re.DOTALL)
    assert "--exclude secrets" in rsync


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((ROOT / "compose.yml").read_text())


def test_the_hub_service_is_as_it_was(compose):
    hub = compose["services"]["sonos-hub"]
    assert hub["network_mode"] == "host"
    assert hub["restart"] == "unless-stopped"
    assert "profiles" not in hub  # always on


def test_caddy_is_a_second_service_only_where_https_is_set_up(compose):
    caddy = compose["services"]["caddy"]
    # Off unless the machine's .env sets COMPOSE_PROFILES=https: a clone without a domain and a
    # token runs the hub alone, as before.
    assert caddy["profiles"] == ["https"]
    assert caddy["build"] == "caddy"
    assert caddy["network_mode"] == "host"  # ports 80 and 443 on the hub machine
    assert caddy["restart"] == "unless-stopped"
    assert sorted(caddy["volumes"]) == ["caddy_config:/config", "caddy_data:/data"]
    assert set(compose["volumes"]) == {"caddy_data", "caddy_config"}
    # The names from .env; the hub's port is the one Caddy proxies to.
    assert caddy["environment"] == {
        "HUB_DOMAIN": "${HUB_DOMAIN:-}",
        "HUB_HOST": "${HUB_HOST:-}",
        "HUB_INTERNAL_PORT": "${SONOS_HUB_PORT:-8080}",
    }
    # The token only from secrets/, never from .env (which the hub reads too).
    assert caddy["env_file"] == [{"path": "secrets/caddy.env", "required": True}]


def test_caddy_is_built_from_the_official_images_pinned_to_one_release():
    dockerfile = (CADDY / "Dockerfile").read_text()
    [version] = re.findall(r"^ARG CADDY_VERSION=(\S+)$", dockerfile, re.MULTILINE)
    assert re.fullmatch(r"2\.\d+\.\d+", version)
    froms = re.findall(r"^FROM (\S+)", dockerfile, re.MULTILINE)
    assert froms == ["caddy:${CADDY_VERSION}-builder", "caddy:${CADDY_VERSION}"]
    assert re.search(
        r"xcaddy build .*--with github\.com/caddy-dns/cloudflare@v\d+\.\d+\.\d+\b", dockerfile
    )


@pytest.fixture(scope="module")
def caddyfile():
    return (CADDY / "Caddyfile").read_text()


def test_the_caddyfile_takes_its_names_and_port_from_the_environment(caddyfile):
    sites = re.findall(r"^(\S+) \{$", caddyfile, re.MULTILINE)
    # The wildcard certificate's names, then plain http for the old names (the TV's).
    assert sites == ["*.{$HUB_DOMAIN}", ":80"]
    assert "@hub host {$HUB_HOST}" in caddyfile
    assert caddyfile.count("reverse_proxy 127.0.0.1:{$HUB_INTERNAL_PORT}") == 2  # https and http


def test_the_token_is_read_when_used_never_written_into_the_config(caddyfile):
    # {$VAR} is put in when the Caddyfile is read, so it would land in Caddy's saved config;
    # {env.VAR} is read by the DNS module itself.
    assert "dns cloudflare {env.CF_API_TOKEN}" in caddyfile
    assert "{$CF_API_TOKEN}" not in caddyfile


def test_the_caddyfile_checks_propagation_with_public_resolvers_and_never_redirects(caddyfile):
    # The router answers the home domain itself, so the DNS-01 check asks public resolvers.
    assert "resolvers 1.1.1.1 1.0.0.1" in caddyfile
    # http://sonos keeps serving the app: the TV may not trust Let's Encrypt.
    assert "auto_https disable_redirects" in caddyfile
    assert not re.search(r"^\s*email\b", caddyfile, re.MULTILINE)  # Let's Encrypt needs no email
