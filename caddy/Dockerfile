# syntax=docker/dockerfile:1

# Caddy with the Cloudflare DNS module, for the hub's wildcard certificate (DNS-01). Built here
# from the official images, both pinned to one Caddy release (the builder's xcaddy builds that
# release), and the module pinned to one tag: no third-party prebuilt Caddy.
ARG CADDY_VERSION=2.11.9

FROM caddy:${CADDY_VERSION}-builder AS build
RUN xcaddy build --with github.com/caddy-dns/cloudflare@v0.2.4

FROM caddy:${CADDY_VERSION}
COPY --from=build /usr/bin/caddy /usr/bin/caddy
COPY Caddyfile /etc/caddy/Caddyfile
