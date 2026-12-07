# Sonos Hub

A self-hosted control hub for Sonos S1 speakers: a FastAPI + SoCo backend (`src/sonos_hub`) and a
Svelte web remote (`web/`), run as one Docker container on a machine on the home LAN.

Settings are environment variables (prefix `SONOS_HUB_`), read from `.env`; see `.env.example`.

## Run with Docker

```sh
cp .env.example .env          # set SONOS_HUB_SUBNET to your LAN, e.g. 192.168.1.0/24
mkdir -p data                 # the SQLite cache; the container runs as uid 1000
docker compose up -d --build
docker compose ps             # STATUS shows (healthy) once /api/health answers
```

The container runs as uid 1000, so `data/` must be writable by uid 1000. If your user has
another uid (`id -u`), or Docker created `data/` as root, the hub can't open its database
(`docker compose logs` says so): run `sudo chown 1000:1000 data`, then
`docker compose restart`.

Open `http://192.168.1.10:8080` (the hub machine's address), then Settings › Discover speakers.
The hub answers only to IP addresses, `localhost` and the host names listed in
`SONOS_HUB_ALLOWED_HOSTS` (e.g. `hub.local`, to open `http://hub.local:8080`), and refuses
commands sent by other web sites' pages.
The container uses the host network: port `8080` (HTTP, `SONOS_HUB_PORT`) and `1401` (UPnP
events from the speakers, `SONOS_HUB_EVENT_PORT`) must be free on the host.

### A friendly address (optional)

To open the hub as `http://sonos` from phones and the TV:

1. On your router, give the hub machine a fixed DHCP address with a host name (most ASUS
   routers: LAN › DHCP Server › Manually Assigned IP — MAC, `192.168.1.10`, host name `sonos`).
   The router's DNS then answers `sonos` → `192.168.1.10`.
2. DNS can't carry a port, so serve on port 80. The container runs as a normal user, so let
   unprivileged processes bind it on the hub machine, then set the port and name:

   ```sh
   echo net.ipv4.ip_unprivileged_port_start=80 | sudo tee /etc/sysctl.d/60-sonos-hub-port80.conf
   sudo sysctl -p /etc/sysctl.d/60-sonos-hub-port80.conf
   printf 'SONOS_HUB_PORT=80\nSONOS_HUB_ALLOWED_HOSTS=sonos\n' >> .env
   docker compose up -d
   ```

## Deploy to the hub machine

`HUB_SSH` is the hub machine's SSH alias or `user@host`. Its `~/sonos-hub/.env` is written once,
on that machine; the deploy never copies your local `.env` or `data/`.

```sh
ssh $HUB_SSH 'mkdir -p ~/sonos-hub/data && echo SONOS_HUB_SUBNET=192.168.1.0/24 > ~/sonos-hub/.env'   # first time only

rsync -a --exclude .git --exclude node_modules --exclude .venv --exclude data --exclude .env \
  --exclude .superpowers --exclude web/dist --exclude web/test-results \
  --exclude web/playwright-report --exclude __pycache__ --exclude .pytest_cache \
  --exclude .ruff_cache --exclude tasks ./ $HUB_SSH:~/sonos-hub/
ssh $HUB_SSH 'cd ~/sonos-hub && docker compose up -d --build'
ssh $HUB_SSH 'docker compose -f ~/sonos-hub/compose.yml ps'
```

Logs: `docker compose logs -f` (Docker keeps 3 × 10 MB); set `SONOS_HUB_LOG_LEVEL=DEBUG` for more.
`restart: unless-stopped` brings the hub back after a reboot (Docker must be enabled:
`systemctl is-enabled docker`). Known speakers come from the SQLite cache at start; Discover is
only needed when speakers are added or move.

## Develop

```sh
uv sync                                                        # Python 3.12 + dev tools
mkdir -p data                                                  # the SQLite cache
SONOS_HUB_FAKE=true SONOS_HUB_DB_PATH=data/hub.db uv run sonos-hub   # placeholder home, no speakers
(cd web && npm ci && npm run dev)                              # SPA on Vite, proxied to :8080
```

Drop `SONOS_HUB_FAKE` to drive real speakers.

## Test

```sh
uv run pytest                          # unit + API tests (no network)
uv run pytest -m live                  # real speakers, silent; reads SONOS_HUB_* from .env
uv run ruff check . && uv run ruff format --check .
(cd web && npm test)                   # vitest
(cd web && npx playwright install chromium && npm run e2e)   # Playwright against FAKE hubs
```
