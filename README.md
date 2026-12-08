# Sonos Hub

**A fast, self-hosted web remote for Sonos S1 systems.** One small Docker container on your home
network replaces the day-to-day use of the Sonos S1 app: every phone, PC and TV browser gets a live
view of every room, with play/pause, volume, grouping, Favorites, radio, your Spotify library, the
queue, room settings and alarms, all on a black studio rack with an amber dot-matrix display. No
account and no cloud of its own: the hub goes online only to Spotify (optional, with a Client ID of
your own), to Deezer for song tempos (no key; it can be turned off), and for the display's cover
art and station logos. Nothing else leaves your home.

![License: MIT](https://img.shields.io/badge/license-MIT-blue)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Sonos S1](https://img.shields.io/badge/Sonos-S1-black)
![Status: plans 1 and 3 of 5](https://img.shields.io/badge/status-plans%201%20and%203%20of%205-orange)

<p align="center">
  <img src="docs/images/rooms-phone.png" alt="The Rooms screen on a phone: the amber dot-matrix display shows what plays, over channel strips with an LED volume ladder, a fader and transport keys" width="320">
</p>

---

## Contents

- [Why](#why)
- [What it does](#what-it-does)
- [Screenshots](#screenshots)
- [The display](#the-display)
- [How it works](#how-it-works)
- [Quick start (Docker)](#quick-start-docker)
- [Settings](#settings)
- [Spotify](#spotify)
- [A friendly address](#a-friendly-address)
- [Install as an app](#install-as-an-app)
- [HTTPS with Caddy + Cloudflare DNS](#https-with-caddy--cloudflare-dns)
- [Deploy to a hub machine](#deploy-to-a-hub-machine)
- [Security model](#security-model)
- [Develop and test](#develop-and-test)
- [Project layout](#project-layout)
- [Limitations](#limitations)
- [Credits and license](#credits-and-license)

## Why

The Sonos S1 app is slow to open, slow to reflect changes, and awkward for everyday tasks like
"put the kitchen with the living room and turn it down". But every S1 speaker still runs a complete
local control API on port 1400 — the same UPnP/SOAP interface the app uses — and pushes change
events to anyone who subscribes.

S1 is also a stable target: older players such as the Play:5 (gen 1) and Connect:Amp (gen 1) can never move to
S2, and S1 and S2 can't share a system, so an S1 household stays S1. Sonos Hub builds on that local
API with the excellent [SoCo](https://github.com/SoCo/SoCo) library and puts a quick, phone-friendly
web app in front of it.

## What it does

**Today (plans 1 and 3, and the rack UI):**

- **A studio rack.** Each group is a channel strip, with a fader and an LED ladder for its volume and
  keys with LEDs; its **CONTROLS** key slides the room settings open inside the strip, as knobs and
  bat-handle toggles. An amber dot-matrix display at the top of every screen shows what's playing,
  the hub's messages and short entries. On the key row under it, the selector keys **ROOMS**,
  **MUSIC**, **QUEUE** and **SETUP** sit at the left and **DISP** and **TAP** at the right, on a
  phone and on a PC. See [The display](#the-display). **Settings › Display › ICON KEYS** puts
  symbols on the keys instead of words, every key under the display included (off at first; each
  device keeps its own choice).
- **Live rooms and groups.** Every open screen updates within about half a second of any change — made
  in this app, in the Sonos app, or on the speaker itself.
- **Control.** Play/pause, previous/next, group volume, per-room volume and mute. Keys answer the
  moment you tap, and the hub re-reads the speakers right after every command.
- **Play modes.** Shuffle, repeat (off, all, or the current track), crossfade and a sleep timer (15
  to 90 minutes) on every group's strip. A radio stream has no shuffle or repeat.
- **Grouping.** A per-group sheet with a key for every room, lit while it's in the group, plus **All
  rooms** in one tap.
- **Music.** Your Sonos Favorites, your own list of internet radio stations (http or https), and the
  queue — play from any track, reorder, remove, clear.
- **Spotify.** Browse your recently played lists, playlists, saved albums and Liked Songs, or search
  Spotify, and play on any group — now, next, or at the end of the queue. The speakers stream it
  themselves with the Spotify account linked in the Sonos app; no audio passes through the hub. See
  [Spotify](#spotify).
- **Rooms.** Rename a room (typed into the display) on the speakers themselves, so the Sonos app
  shows the new name too. Pair two speakers of the same model into a stereo pair, and separate them
  again.
- **Room settings.** Under each strip's **CONTROLS** key: bass, treble and balance (knobs: drag up
  or down, or use the arrow keys), loudness, the status light, the touch-control lock, and a
  line-in's name and level — read from and written to the speaker, so the Sonos app agrees. A
  grouped strip has a key for each of its rooms, to pick the one you adjust. They open inside the
  strip, one strip at a time, so the display stays in view and shows each knob's value as it turns.
- **Spectrum bars on the beat.** The display's bars pulse at the tempo of the song playing, which the
  hub looks up on Deezer; a **TAP** key locks them to the beat. See [The display](#the-display).
- **Alarms.** Your Sonos alarms — add, change, turn on or off, delete: room, time, days, volume, music
  (a Favorite, a radio station, the room's queue or the Sonos chime) and how long it plays. The
  speakers keep them, so they go off even when the hub is off.
- **Discover on demand.** Finds speakers by multicast, falls back to scanning your subnet, and
  remembers them by their Sonos ID, so a speaker that changes IP address is still the same room.
  Stereo pairs show as one room.
- **Stays up.** Survives reboots of the hub machine and of speakers, unplugged speakers, flaky
  Wi-Fi and phones that go to sleep. See [Finding speakers and staying up](#finding-speakers-and-staying-up).
- **Safe on a shared network.** No accounts by design, but other web pages can't drive your speakers.
  See [Security model](#security-model).
- **An app on every device.** With the hub on HTTPS, **Settings › Display › INSTALL** saves it as an
  app on a PC, Mac, Android phone or iPhone: its own icon, and no browser around it. See
  [Install as an app](#install-as-an-app).

**Roadmap:**

| Plan | Adds |
|---|---|
| 2 | Schedules (e.g. a room on at 10:00 and off at sunset, quiet hours at night) and resuming what was playing after a restart |
| 3 | **Done:** your Spotify library on the speakers, renaming rooms, room settings, play modes and the sleep timer, stereo pairs, and Sonos alarms |
| Rack UI | **Done:** the studio-rack look, the amber display (now playing with cover art in dots, tempo-locked spectrum, messages, idle animations), room controls in each strip, icon keys, and HTTPS with an installable app |
| 4 | **PC channels:** stream any app's audio from a Windows PC to any room, several channels per PC |
| 5 | A big-screen dashboard for a smart-TV browser |

## Screenshots

All screenshots come from the built-in demo mode (`SONOS_HUB_FAKE=true`), which simulates a
four-room home, so you can try the app without any speakers.

| Rooms | Grouping | Music | Queue |
|---|---|---|---|
| <img src="docs/images/rooms-phone.png" alt="Rooms: the display over channel strips, each with now playing, an LED ladder and fader for the volume, transport and MUTE keys, SHUF, RPT, XFADE and SLEEP, Group, Music and Queue, and Controls" width="200"> | <img src="docs/images/group-sheet.png" alt="Group sheet: a key for each room, lit while it plays in the group, each with its own fader and MUTE" width="200"> | <img src="docs/images/picker.png" alt="Music: SPOTIFY, FAVES and RADIO source keys over the saved stations; the display names the source and the rooms it plays to" width="200"> | <img src="docs/images/queue.png" alt="Queue as a track index: numbered tracks with their lengths, CLEAR and EDIT; the display counts the tracks" width="200"> |

| Spotify | Room controls | Rooms in Settings | Alarms |
|---|---|---|---|
| <img src="docs/images/spotify-picker.png" alt="Music's Spotify source: RECENT, LISTS, ALBUMS, LIKED and SEARCH keys over rows for a playlist, Liked Songs, an album and songs, each with a ⋯ key" width="200"> | <img src="docs/images/room-settings.png" alt="A channel strip with CONTROLS open: keys for Living Room, Den and Kitchen with Den picked, its bass, treble and balance knobs, and loudness, light and lock toggles; the display above shows DEN · BASS +3" width="200"> | <img src="docs/images/settings-rooms.png" alt="Settings, Rooms: each room on a tape label with Rename and Pair keys" width="200"> | <img src="docs/images/alarms.png" alt="Settings, Alarms: two alarms with on/off toggles, Edit and Delete, and Add alarm" width="200"> |

| Settings and Discover | Icon keys | On a wider screen |
|---|---|---|
| <img src="docs/images/settings-discover.png" alt="Settings with Discover's results: four speakers, each with its model and address" width="200"> | <img src="docs/images/icon-keys.png" alt="Rooms with ICON KEYS on: symbols instead of words on the keys, a speaker, a note, a list and a gear for the selector keys under the display, a screen and a metronome for DISP and TAP, and symbols for each strip's keys" width="200"> | <img src="docs/images/rooms-desktop.png" alt="The console on a desktop browser: the display across the top with its key row under it, ROOMS, MUSIC, QUEUE and SETUP at the left and DISP and TAP at the right, and channel strips side by side" width="560"> |

## The display

The amber dot-matrix display at the top of every screen is the app's voice: what's playing, the
hub's messages, and short entries such as a room's new name. Nothing lives only in its dots: a screen
reader can read what it shows, and the page always has the full title too.

<p align="center">
  <img src="docs/images/display-now-playing.png" alt="The display, now playing: the cover art in amber dots, LIVING ROOM + DEN + KITCHEN, MORNING JAZZ · EXAMPLE ARTIST, 1:23 of 3:35 over a progress bar, and its key row under it: ROOMS, MUSIC, QUEUE and SETUP at the left, DISP and TAP at the right" width="720">
</p>

**Modes.** While it shows a group, **DISP** (or a tap on the dots) cycles three modes, and each
device remembers its choice:

- **Now playing** (above): the cover art in finer dots, four to each of the display's own and in
  five brightnesses (a note or a radio when there's none), the rooms, the title, artist and album,
  scrolling when they don't fit, and the time with a progress bar. **Settings › Display ›
  CONTRAST BOOST** (on by default, kept by each device) darkens the art's middle tones so covers
  stand out more.
- **Spectrum** (below): bars that pulse on the song's beat. They stop when it pauses, drop at a new
  song and scale with the group's volume.
- **Clock:** the time and the date.

<p align="center">
  <img src="docs/images/display-spectrum.png" alt="The display in spectrum mode: a row of amber bars, taller at the bass end" width="720">
</p>

**Idle.** When nothing plays, tape reels, a clock and a roll call of the rooms take turns, 3 minutes
each.

<p align="center">
  <img src="docs/images/display-clock.png" alt="The display idle, showing its clock: 21:30 and MON 07 DEC in large dots" width="720">
</p>

**Which group it shows.** The one you last controlled: its strip's **SEL** light is lit, and the
**MUSIC** and **QUEUE** selector keys under the display open that group. Three minutes after you
last touched one, and always on a TV (it has no touch screen), the display takes the playing groups
in turn, 20 seconds each. Music, Queue and a group's sheet show their own group.

**Messages** appear on the display, wrapped over its four lines, a page every 3 seconds when they're
long. A notice clears after about 4 seconds; an error stays until you tap the dots or press
**DISP**, or a newer message takes its place. Several wait their turn.

**Short entries** (renaming a room, a Spotify search, pasting the Spotify address) are typed into the
display, with **CANCEL** and **SAVE** (**ENTER** for a search) in place of **DISP** and **TAP** under
it; the selector keys stay. It's a real text box, so a phone's keyboard, paste and screen readers
work as usual.

**TAP locks the beat.** The bars run at the song's tempo, but on their own they can't land on the
beat: Deezer gives no beat position, and the speakers report where a song is only to the second. Tap
**TAP** on the beat 4 or more times: the bars lock to your taps on every screen, the TV too, until the
song pauses or changes, or you jump to another point in it. Your taps set the song's tempo too when
Deezer has none for it or clearly disagrees (by more than 8 %, and not just by half or double); the
hub keeps that tempo for the song. TAP works with TEMPO LOOKUP off.

**Tempo and privacy.** To find a song's tempo, the hub sends the title and artist of the song playing
to [Deezer](https://www.deezer.com/)'s public API, which needs no account or key. The answer, or that
Deezer had none, is kept in `data/hub.db`, so a song is asked about once (one Deezer didn't know, again
after 30 days). **Settings › Display › TEMPO LOOKUP** turns it off: the hub stops asking and shows no
tempo of Deezer's. Songs whose tempo you tapped keep it; the others' bars fall back to a generic
animation.

**Easy on the device.** The display repaints at most 20 times a second (10 on a TV), only when its
dots change, and not at all while the page is hidden. With your system's reduce-motion setting on,
text stops scrolling and animations hold still.

## How it works

![Architecture: browsers talk to the hub's guarded REST API and WebSocket; the StateHub keeps one live model of the house through the SonosGateway; speakers answer SOAP on port 1400 and push UPnP events to port 1401; the hub goes online over HTTPS only for Spotify (optional), song tempos from Deezer, and cover art and station logos for the display](docs/images/architecture.svg)

The hub is one Python process:

- **SonosGateway** is the only code that talks to speakers. The real one wraps SoCo; a fake one
  simulates a home for the demo mode and the test suites. Everything above it — the API, the live
  state, the web app — is the same in both.
- **StateHub** keeps a single model of the house: rooms, groups, what's playing, volumes. It rebuilds
  it when a speaker sends an event, after every command, and every 60 seconds as a safety net. Bursts
  of events collapse into one reading, and only real changes are sent out.
- **The API** takes commands over REST and pushes the whole house to every browser over one
  WebSocket. Browsers never ask speakers anything; they just render what the hub sends.
- **Spotify** (optional) is read through Spotify's Web API, as you, for browsing and search only. To
  play, the hub hands the group's coordinator a Spotify link through Sonos's ShareLink; the speaker
  adds it to its queue and streams it with the Spotify account linked in the Sonos app. No audio
  passes through the hub.
- **Song tempos**: when a group's song changes, the hub looks up its tempo on Deezer in the
  background (unless you turn that off) and sends it with the group, so every screen's spectrum bars
  pulse at it. A beat tapped on **TAP** goes to the hub too, timed by the hub's clock, and every
  screen's bars lock to it.
- **Art for the display.** A browser won't let a page read the pixels of an image from another
  address, so the display's cover art comes through the hub's art pass-through, `/api/art`. It
  fetches only from your speakers, Spotify's image servers and your stations' logos. On an https
  page (the installed app) the lists' http art comes through it too: a secure page may not load an
  http image, and a speaker serves its art over http only.
- **SQLite** remembers speakers (by Sonos ID), your radio stations, the Spotify sign-in, the name a
  stereo pair's right speaker had before it was paired, song tempos, and the hub's own settings.

### A tap, end to end

![Sequence of a tap: the button changes at once, the command goes to the speaker over SOAP, the speaker's UPnP event triggers a refresh, and the new state reaches every open screen](docs/images/tap-sequence.svg)

After every command the hub reads the speakers again and pushes what they actually report, so no
screen waits for an event. Speaker events carry everything else — a change made in the Sonos app or
on a speaker's own buttons reaches every open screen in about 0.4 s on a typical home network.

### Finding speakers and staying up

![Discovery: multicast first, then a scan of port 1400 across the subnet, saved by Sonos ID. Recovery: cached speakers at start-up, a 30-second back-off for unreachable speakers, self-healing event subscriptions and browser reconnects](docs/images/discovery-and-recovery.svg)

- **Discover** runs only when you press it. Known speakers are cached, so a restart doesn't scan.
- **An unplugged speaker** shows as offline after one request that gets no answer within 3 seconds.
  After that, ordinary refreshes skip it so it never slows down the rest of the house; the
  once-a-minute check asks it again (no more than every 30 seconds) and brings it back when it
  answers. A command sent straight to it is always tried.
- **Event subscriptions heal themselves.** If a speaker reboots or a renewal fails, the hub
  subscribes again on its next pass.
- **Browsers reconnect.** The hub pings a screen whenever it has had nothing to send for 20 seconds.
  A screen that hears nothing for 45 seconds, or wakes from sleep without a connection, reconnects at
  once; a dropped or refused connection is retried after 1, 2, 5 and then every 10 seconds. Either
  way the screen receives the whole house again.

## Quick start (Docker)

You need a machine that's always on (a mini PC, NAS or Raspberry Pi-class box) with Docker, on the
**same network as the speakers**. The container uses host networking because speakers send their
events straight to the hub.

```sh
git clone https://github.com/rhoulihan/sonos-hub.git && cd sonos-hub
cp .env.example .env          # set SONOS_HUB_SUBNET to your LAN, e.g. 192.168.1.0/24
mkdir -p data                 # the SQLite cache; the container runs as uid 1000
docker compose up -d --build
docker compose ps             # STATUS shows (healthy) once /api/health answers
```

Open `http://192.168.1.10:8080` (your hub machine's address), go to **Settings › Discover speakers**,
and you're done.

Ports `8080` (the web app, `SONOS_HUB_PORT`) and `1401` (speaker events, `SONOS_HUB_EVENT_PORT`) must
be free on the host.

The container runs as uid 1000, so `data/` must be writable by uid 1000. If your user has another uid
(`id -u`), or Docker created `data/` as root, the hub can't open its database (`docker compose logs`
says so): run `sudo chown 1000:1000 data`, then `docker compose restart`.

**Just want to look?** Run it in demo mode with no speakers at all:
`SONOS_HUB_FAKE=true` in `.env`.

## Settings

All settings are environment variables, read from `.env` (see `.env.example`). All are optional.

| Variable | Default | What it does |
|---|---|---|
| `SONOS_HUB_SUBNET` | `192.168.1.0/24` | Network scanned when multicast discovery finds nothing. IPv4, `/22` or smaller. |
| `SONOS_HUB_PORT` | `8080` | Port for the web app and API. |
| `SONOS_HUB_BIND` | `0.0.0.0` | Address the web app and API listen on. `127.0.0.1` behind Caddy, so Caddy is the only way in. See [HTTPS](#https-with-caddy--cloudflare-dns). |
| `SONOS_HUB_EVENT_PORT` | `1401` | Port speakers send their change events to. |
| `SONOS_HUB_ALLOWED_HOSTS` | *(none)* | Host names the hub answers to besides IP addresses and `localhost`, comma-separated, e.g. `sonos`. |
| `SONOS_HUB_SECURE_URL` | *(none)* | The hub's HTTPS address, e.g. `https://sonos.home.example.com`: where **INSTALL** sends a browser that opened the hub over plain http. Its host must be in `SONOS_HUB_ALLOWED_HOSTS`. |
| `SONOS_HUB_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. |
| `SONOS_HUB_SPOTIFY_CLIENT_ID` | *(none)* | The Client ID of your Spotify developer app; empty leaves Spotify off. See [Spotify](#spotify). |
| `SONOS_HUB_FAKE` | `false` | Demo mode: a simulated four-room home, no network access. |
| `SONOS_HUB_DB_PATH` | `/data/hub.db` | SQLite file. Only change it when running outside Docker. |
| `SONOS_HUB_STATIC_DIR` | `web/dist` | Built web app. Only change it when running outside Docker. |

The display's tempo lookup is set in the app instead, in **Settings › Display › TEMPO LOOKUP** (on at
first), and kept in `data/hub.db`. Two more there belong to each device, kept by its browser rather
than the hub: **CONTRAST BOOST** (on at first: covers with more contrast in the display's dots)
and **ICON KEYS** (off at first: symbols instead of words on the keys; a key named by data, such as
a room or a day, keeps its words, and a screen reader still hears the words). **INSTALL**, beside
them, saves the app on the device (see [Install as an app](#install-as-an-app)).

## Spotify

Sonos Hub browses your Spotify library through Spotify's Web API, and the speakers play it through
the Spotify account already linked in the Sonos S1 app (link it there first). Spotify needs a
developer app of your own for the hub to sign in with; it has a Client ID but no secret.

1. **Create the app.** On [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard),
   signed in with a Spotify **Premium** account, choose **Create app**. Any name and description
   will do. Add the redirect URI exactly `http://127.0.0.1:8888/callback`, tick **Web API**, and
   save. Nothing needs to run at that address: Spotify only allows plain http for `127.0.0.1`.
2. **Give the hub the Client ID.** Copy it from the app's settings into the hub machine's `.env`
   as `SONOS_HUB_SPOTIFY_CLIENT_ID=<your Client ID>`, then run `docker compose up -d`, which
   recreates the container so it reads it. The Client ID belongs in `.env` only, never in git.
3. **Connect.** In **Settings › Spotify**, choose **Connect**: the steps open on the page, and a
   **PASTE ADDRESS** box opens in the display. Choose **Open Spotify** and approve. Your browser
   then shows an error page at `127.0.0.1` — that's expected. Copy the whole address from its
   address bar, paste it into the display's box, and choose **SAVE**. It works from any phone or PC
   on your network; finish within 10 minutes of choosing Connect.

<p align="center">
  <img src="docs/images/spotify-connect.png" alt="Settings, Spotify: connected as Demo User, reconnect by June 1, 2027, with Reconnect and Disconnect and the three steps to connect with Open Spotify; the display above shows its PASTE ADDRESS box with CANCEL and SAVE" width="320">
</p>

Then **Music**'s **Spotify** source lists **Recent** (the playlists, albums, Liked Songs and songs
you played lately, from the hub or any Spotify app, newest first), **Lists** (your playlists),
**Albums** and **Liked** (50 at a time, with **Load more**), and **Search** (typed into the display,
from 2 characters). A tap on a row plays it on the group in place of its queue; a row's **⋯** key
offers **Play now**, **Play next** and **Add to queue**. **Play Liked Songs** plays your newest 100
liked songs that can play: the first at once, the rest queued behind it.

**Reconnect every 6 months.** Spotify ends the hub's sign-in 6 months after you connect, and using it
doesn't extend that. Settings › Spotify shows the day ("reconnect by June 1, 2027") and says
**Reconnect soon** in the last 14 days; **Reconnect** runs the same three steps. **Disconnect**
makes the hub forget the sign-in; to withdraw the app's access at Spotify too, remove it from your
Spotify account's apps page.

**Development Mode.** A new Spotify app runs in Development Mode, which is all the hub needs, with
these limits:

- The app's owner must keep a Premium subscription, or the app stops working.
- At most 5 Spotify accounts may use the app; other than the owner's, each must be added to the
  app's user list first.
- A search returns at most 10 tracks, 10 albums and 10 playlists.
- Spotify won't list the songs of playlists you don't own or collaborate on. The hub never needs
  them: the speakers expand a playlist themselves, so playlists you follow play fine.

**Long playlists.** A speaker can take a while to add a long playlist or album, so the hub gives it
up to 2 minutes. If it is still at it after that, the hub says so ("Den is still adding — it may
take a moment") and doesn't mark the speaker offline. The speaker usually finishes, but the hub
starts nothing: after a tap, your old queue is still there, with the new music after it.

## A friendly address

To open the hub as `http://sonos` from phones and the TV instead of an IP address and port:

1. **Give it a name on your router.** Give the hub machine a fixed DHCP address with a host name (on
   most ASUS routers: LAN › DHCP Server › Manually Assigned IP — MAC, `192.168.1.10`, host name
   `sonos`). The router's DNS then answers `sonos` → `192.168.1.10`.
2. **Serve on port 80**, since DNS can't carry a port. The container runs as a normal user, so let
   unprivileged processes bind port 80 on the hub machine, then set the port and the name:

   ```sh
   echo net.ipv4.ip_unprivileged_port_start=80 | sudo tee /etc/sysctl.d/60-sonos-hub-port80.conf
   sudo sysctl -p /etc/sysctl.d/60-sonos-hub-port80.conf
   printf 'SONOS_HUB_PORT=80\nSONOS_HUB_ALLOWED_HOSTS=sonos\n' >> .env
   docker compose up -d
   ```

3. **Type it with the scheme:** `http://sonos`. Many browsers, especially on TVs, treat a bare word
   as a search.

> **Windows can't find `sonos`?** Windows won't send a one-word name to DNS unless the network gives it
> a domain suffix. Either set a local domain on your router (for example `home.arpa`, the name reserved
> for home networks) and reconnect, or add `192.168.1.10 sonos` to
> `C:\Windows\System32\drivers\etc\hosts` from an administrator prompt. If you use the domain, add the
> full name too: `SONOS_HUB_ALLOWED_HOSTS=sonos,sonos.home.arpa`.

With [HTTPS through Caddy](#https-with-caddy--cloudflare-dns), Caddy serves port 80 for these names
and the hub stays on port 8080: skip step 2.

## Install as an app

Installed, the hub opens like any other app: its own icon on the home screen, dock or Start menu,
and no address bar or tabs around it. Browsers install only from a secure (https) page, so the hub
needs [HTTPS](#https-with-caddy--cloudflare-dns) first. Then open
`https://sonos.home.example.com` (your hub's secure address) and go to
**Settings › Display › INSTALL**. The line beside the key says what to do in each browser:

| Device | Browser | How |
|---|---|---|
| Windows PC, Mac, Linux | Chrome or Edge | **INSTALL**, then **Install**. Or the install icon at the right of the address bar. |
| Mac | Safari 17 or later | **File › Add to Dock**. |
| Android | Chrome | **INSTALL**, then **Install**. Or the menu's **Add to Home screen › Install**. |
| iPhone, iPad | Safari (or any browser there) | **Share**, then **Add to Home Screen**, then **Add**. |

Firefox installs no web apps on a PC; **INSTALL** says to open the hub in Chrome or Edge. Opened
over plain http (`http://sonos`), **INSTALL** takes you to the secure address, at Settings, to
install from there (`SONOS_HUB_SECURE_URL`). Once installed, **INSTALL** reads **INSTALLED**.

The app is the same hub: nothing is cached on the device, and it needs the hub on your network as
the browser did. The TV's browser can't install it, and needs nothing new: it keeps using
`http://sonos`.

A device's own settings (**ICON KEYS**, **CONTRAST BOOST** and the display mode **DISP** picks)
are kept by its browser for each address: `http://sonos` and the installed app each keep their
own, so set them again in the app.

## HTTPS with Caddy + Cloudflare DNS

[Caddy](https://caddyserver.com/) runs beside the hub as a second container, `caddy` in
`compose.yml`, built from `caddy/` with Cloudflare's DNS module. It serves the hub at a secure
address such as `https://sonos.home.example.com`, with a free Let's Encrypt certificate for
`*.home.example.com`. It keeps serving plain `http://sonos`, and the hub's IP address, on port 80,
with no redirect: an older TV browser may not trust Let's Encrypt.

The certificate comes by DNS: Caddy proves you own the domain by adding a record in Cloudflare
through its API, so nothing on your network is opened to the internet, and the name needs no public
DNS record. You need a domain whose DNS is on Cloudflare; `example.com` below stands for yours, and
`home.example.com` for the part of it your home network uses.

1. **Your router's local domain.** Set it to `home.example.com` (on most ASUS routers: LAN › DHCP
   Server › Domain Name). The router then answers `sonos.home.example.com` with the hub machine's
   address, as it answers `sonos` (see [A friendly address](#a-friendly-address)). Devices pick it
   up when they reconnect.
2. **A Cloudflare API token.** In the Cloudflare dashboard: **My Profile › API Tokens › Create
   Token**, the **Edit zone DNS** template. Permissions: **Zone · DNS · Edit** and **Zone · Zone ·
   Read**; Zone Resources: **Include › Specific zone › example.com**. Create it and copy it: it is
   shown once.
3. **The token, on the hub machine only.** It may change your domain's DNS, so it goes in
   `~/sonos-hub/secrets/caddy.env`, which git, the Docker images and the deploy below all leave
   out:

   ```sh
   cd ~/sonos-hub && mkdir -p secrets && chmod 700 secrets
   read -rsp 'Cloudflare token: ' token && (umask 077 && printf 'CF_API_TOKEN=%s\n' "$token" > secrets/caddy.env); unset token
   ```

4. **The hub machine's `.env`.** Turn Caddy on, give it the names, and put the hub on port 8080 of
   `127.0.0.1`, behind Caddy (if `SONOS_HUB_PORT=80` is there from before, this replaces it):

   ```sh
   COMPOSE_PROFILES=https
   HUB_DOMAIN=home.example.com
   HUB_HOST=sonos.home.example.com
   SONOS_HUB_PORT=8080
   SONOS_HUB_BIND=127.0.0.1
   SONOS_HUB_ALLOWED_HOSTS=sonos,sonos.home.example.com
   SONOS_HUB_SECURE_URL=https://sonos.home.example.com
   ```

5. **Start it**, and watch Caddy get the certificate (a minute or so; it says *certificate obtained
   successfully*):

   ```sh
   docker compose up -d --build
   docker compose logs -f caddy
   ```

Then open `https://sonos.home.example.com`. Caddy renews the certificate by itself; it keeps it in
the `caddy_data` volume.

- **Ports.** Caddy takes ports 80 and 443 on the hub machine. The hub itself now answers only on
  `127.0.0.1:8080`, so `http://192.168.1.10:8080` stops working: use `http://sonos` or
  `http://192.168.1.10`.
- **Devices with DNS of their own** can't find the name, which only your router knows: Android's
  Private DNS set to a provider, a browser's secure DNS set to one, iCloud Private Relay. Set them
  back to automatic (or off) on your home network.
- **The certificate is public.** Every Let's Encrypt certificate is published in Certificate
  Transparency logs. A wildcard shows only `*.home.example.com`, not the hub's name.
- **Without Cloudflare,** leave `COMPOSE_PROFILES` out: the hub runs alone, over http, as before.

### Turning HTTPS off

1. **Stop and remove Caddy:**

   ```sh
   docker compose --profile https rm -sf caddy
   ```

2. **Put the hub's `.env` back.** Take out `COMPOSE_PROFILES`, `SONOS_HUB_BIND` and
   `SONOS_HUB_SECURE_URL`, and set `SONOS_HUB_PORT=80` again for `http://sonos` (see
   [A friendly address](#a-friendly-address)), or take it out for port 8080. `HUB_DOMAIN` and
   `HUB_HOST` may stay: only Caddy reads them.
3. **Start the hub** on its own again:

   ```sh
   docker compose up -d
   ```

Your speakers, stations, Spotify sign-in, tempos and settings in `data/` are untouched. Caddy's
certificate stays in the `caddy_data` volume, for when you turn HTTPS back on. Apps installed from
the secure address stop working: use `http://sonos`.

## Deploy to a hub machine

To develop on one machine and run on another: `HUB_SSH` is the hub machine's SSH alias or
`user@host`. Its `~/sonos-hub/.env` is written once, on that machine; the deploy never copies your
local `.env` or `data/`.

```sh
export HUB_SSH=hub@192.168.1.10   # your hub machine: SSH alias or user@host

ssh $HUB_SSH 'mkdir -p ~/sonos-hub/data && echo SONOS_HUB_SUBNET=192.168.1.0/24 > ~/sonos-hub/.env'   # first time only

rsync -a --exclude .git --exclude node_modules --exclude .venv --exclude data --exclude .env \
  --exclude .superpowers --exclude web/dist --exclude web/test-results \
  --exclude web/playwright-report --exclude __pycache__ --exclude .pytest_cache \
  --exclude .ruff_cache --exclude tasks --exclude secrets ./ $HUB_SSH:~/sonos-hub/
ssh $HUB_SSH 'cd ~/sonos-hub && docker compose up -d --build'
ssh $HUB_SSH 'docker compose -f ~/sonos-hub/compose.yml ps'
```

- **Logs:** `docker compose logs -f` (Docker keeps 3 × 10 MB). Set `SONOS_HUB_LOG_LEVEL=DEBUG` for
  more.
- **Reboots:** `restart: unless-stopped` brings the hub back after a reboot, as long as Docker is
  enabled (`systemctl is-enabled docker`).
- **Discover again** only when speakers are added or move; known speakers come from the cache at
  start-up.

## Security model

Sonos Hub is meant for a **trusted home network**: there are no accounts, and anyone who can reach it
on your LAN can control your speakers — just like the Sonos app.

What it does guard against is *other web pages*. Any site you visit could try to send requests to a
device on your LAN, or use DNS rebinding to pose as it. So the hub:

- **answers only to IP addresses, `localhost` and the names in `SONOS_HUB_ALLOWED_HOSTS`.** A request
  addressed to any other name is refused with `400 bad_host`.
- **refuses changes from other origins.** A command whose `Origin` doesn't match the hub's own address
  is refused with `403 forbidden_origin`, and such a WebSocket handshake is rejected. Requests with no
  `Origin` at all — `curl`, scripts — are allowed.

**Spotify.** Once connected, the hub keeps your Spotify sign-in (a refresh token, not your
password) in `data/hub.db`, which only the hub's own user can read. No API route returns the token
and it is never logged. But anyone who can open the hub can browse your Spotify library —
playlists, saved albums, Liked Songs and what you played lately — play it on your speakers, and
disconnect it.

**What goes online.** Besides Spotify, the hub asks the internet for two things: the tempo of each
song that plays, from Deezer (its title and artist go there; see
[Tempo and privacy](#the-display), and **Settings › Display › TEMPO LOOKUP** to turn it off), and
cover art and station logos for the display (and, on the https app, for the lists). Its art
pass-through fetches only images, and only from your speakers, Spotify's image servers and the
hosts of your saved stations' logos (never another address on your network), so it is no open
proxy.

**HTTPS.** With [Caddy](#https-with-caddy--cloudflare-dns) the hub listens on `127.0.0.1` only, and
Caddy is the way in, on ports 80 and 443. The hub believes Caddy alone about whether a request came
over https (`X-Forwarded-Proto`, from `127.0.0.1`), so it can match an https page's `Origin`. The
Cloudflare token stays in `secrets/` on the hub machine, and Caddy reads it as it uses it, so it is
not written into Caddy's saved config.

**Never port-forward the hub to the internet.**

## Develop and test

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you) and Node.js 22 with npm.

Start the hub in demo mode — it keeps running in this terminal:

```sh
uv sync                                                        # Python 3.12 + dev tools
mkdir -p data                                                  # the SQLite cache
SONOS_HUB_FAKE=true SONOS_HUB_DB_PATH=data/hub.db uv run sonos-hub   # demo home, no speakers
```

Then, in a second terminal, the web app with live reload (open the URL Vite prints):

```sh
(cd web && npm ci && npm run dev)                              # Vite, proxying /api and /ws to :8080
```

Drop `SONOS_HUB_FAKE` to drive real speakers.

Tests (the Playwright suite starts its own hubs, so it needs `uv` on your `PATH`):

```sh
uv run pytest                          # unit + API tests (no network)
uv run pytest -m live                  # real speakers, silent; reads SONOS_HUB_* from .env
uv run ruff check . && uv run ruff format --check .
(cd web && npm test)                   # vitest
(cd web && npm run check:tv)           # build; the TV's bundle has nothing newer than ES2019
(cd web && npx playwright install chromium && npm run e2e)   # Playwright against demo-mode hubs
(cd web && npm run screenshots)        # this README's screenshots, from a demo-mode hub
```

**Test suites:**

| Suite | Covers |
|---|---|
| `uv run pytest` | The backend, against a simulated home and SoCo stand-ins; nothing touches the network. |
| `uv run pytest -m live` | Your real speakers, read-only or writing back the value already there, so nothing plays. Skips unless `SONOS_HUB_SUBNET` and `SONOS_HUB_LIVE_ROOMS` are set in `.env`. With `SONOS_HUB_SPOTIFY_LIVE=1` it also adds Spotify music to a stopped group's queue and removes exactly what it added. |
| `npm test` (vitest) | Components and state logic in the web app. |
| `npm run e2e` (Playwright) | The real built app against a real demo-mode hub per test. |

**Old browsers.** The web app is built with `@vitejs/plugin-legacy` for older TV browsers (about
Chrome 69). The legacy build can't fix modern CSS, so component styles use single-class selectors —
`web/test/chrome69-css.test.js` fails `npm test` otherwise — and avoid newer CSS like flexbox `gap`.
`npm run check:tv` checks that the built JavaScript is plain ES2019, which Chrome 69 can run.

## Project layout

```
src/sonos_hub/
  api.py            REST routes, /ws WebSocket, error mapping, SPA serving
  guard.py          Host allowlist + Origin check
  art_proxy.py      the art pass-through: speaker, Spotify and station-logo images for the display
                    (and, on an https page, the lists' http art)
  state_hub.py      the live model: coalesced refresh, reconcile, push to screens
  gateway.py        the SonosGateway contract and its errors
  soco_gateway.py   the real gateway (SoCo): snapshot, commands, offline back-off
  soco_events.py    UPnP event subscriptions that heal themselves
  soco_library.py   Favorites, radio, the queue and Spotify (ShareLink) on top of SoCo
  soco_alarms.py    Sonos alarms on top of SoCo
  fake_gateway.py   the simulated home for demo mode and tests
  fake_art.py       demo mode's placeholder covers, drawn by the hub (nobody's artwork)
  spotify_auth.py   Spotify sign-in (PKCE with a pasted address) and token refresh
  spotify_library.py  Spotify's Web API: recent, playlists, albums, liked songs, search
  spotify_errors.py the Spotify errors the API turns into codes
  fake_spotify.py   the placeholder Spotify library for demo mode
  discovery.py      multicast + subnet-scan discovery
  tempo.py          song tempos: Deezer lookups, their cache, and beats tapped on TAP
  store.py          SQLite: speakers, stations, the Spotify sign-in, pair names, tempos, settings
  config.py         settings from SONOS_HUB_* environment variables
  model.py          rooms, groups, tracks, favorites, stations
  main.py           wiring and the sonos-hub entry point (uvicorn)
  log_limit.py      keeps repeated speaker warnings from flooding the log
web/src/
  routes/           the display, Rooms, Picker (Music), Queue, Settings and their parts
  kit/              the rack's parts: keys and their symbols, LEDs, faders, knobs, toggles, panels,
                    tape labels
  lib/              API client, live WebSocket store, the display's messages and forms, this
                    device's preferences, formatting
  lib/dots/         the dot-matrix engine: font, text, dithering, frames, beat, canvas painter
web/public/         icon.svg (the app icon's master) and the PNGs drawn from it, manifest.webmanifest,
                    sw.js (the service worker: network only); fonts/: Barlow Condensed and VT323,
                    with their SIL OFL licences
web/scripts/        render-icons.mjs: the icon PNGs from icon.svg (npm run icons)
caddy/              Caddy for HTTPS: its Dockerfile (with the Cloudflare DNS module) and Caddyfile
web/test/           test helpers and the old-browser CSS guard
web/e2e/            Playwright tests (each test starts its own demo-mode hub)
tests/              pytest suites; tests/live/ for real speakers
docs/               design spec, plans, and the images in this README
```

## Limitations

- **S1 only.** The S2 app and firmware use a different, cloud-tied control path. Tested with Play:3,
  Play:5 (gen 1) and Connect:Amp on the final S1 software.
- **No sign-in.** Anyone on your network can use it (see [Security model](#security-model)).
- **The bars follow the song's tempo, not its sound.** The speakers don't share the audio they play,
  so the spectrum is an animation locked to the song's tempo (from Deezer, or from your taps on
  **TAP**), not a meter. A song with no known tempo gets a generic animation. The LED ladder by each
  fader shows the volume setting, not a level.
- **Plays only what Sonos can play.** Favorites, radio streams, the queue, and Spotify tracks,
  albums and playlists — not podcasts, and not an artist as such.
- **Line-in autoplay isn't offered yet.** A speaker's line-in can start playing on its own when
  something is plugged in; the hub leaves that setting alone until it has been checked against the
  Sonos app.
- **Adding Spotify music can be cut short.** If the network fails while the hub is adding music, what
  went in before the failure stays in the queue; your old queue is kept, and nothing starts.
- **Not yet checked on real speakers:**
  - alarms on days you pick yourself (Weekdays, Weekends and Every day are the usual ones), and
    alarms that play an https station;
  - the names rooms get when a stereo pair is made or separated;
  - room settings and the sleep timer read back in the Sonos app.
- **Hand-checked, not automated:** the automated tests never make a sound. Spotify, http and
  https radio, and renaming rooms were checked by hand on real speakers.

## Credits and license

Built on [SoCo](https://github.com/SoCo/SoCo), [FastAPI](https://fastapi.tiangolo.com/),
[Svelte](https://svelte.dev/) and [Vite](https://vite.dev/). Song tempos come from
[Deezer](https://www.deezer.com/)'s public API. The fonts
[Barlow Condensed](https://fonts.google.com/specimen/Barlow+Condensed) and
[VT323](https://fonts.google.com/specimen/VT323) are bundled under the SIL Open Font License (see
`web/public/fonts`). Most of the key symbols (ICON KEYS) are adapted from
[Lucide](https://lucide.dev) icons (ISC License), some of them derived from
[Feather](https://feathericons.com) (MIT License); see `web/src/kit/icons.js` and
`web/public/licenses/lucide-LICENSE.txt` (served with the app). Not affiliated with or endorsed by Sonos, Inc. or Deezer; "Sonos" is
a trademark of Sonos, Inc.

[MIT](LICENSE)
