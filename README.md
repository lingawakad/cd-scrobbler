# cd-scrobbler

Scrobble CD playback to ListenBrainz and Last.fm with mpv.

## Install

```bash
# System dependencies (Fedora example)
sudo dnf install mpv libdiscid libcdio  # libcdio provides cd-info (optional)

pipx install git+https://github.com/lingawakad/cd-scrobbler
# or from a local clone:
pipx install ./cd-scrobbler
```

cd-scrobbler isn't on PyPI, so install it from the repository.

## Setup

### ListenBrainz

Get a ListenBrainz token from https://listenbrainz.org/settings/ and add it to the
config (see [Config](#config)) as `listenbrainz_token`, along with
`listenbrainz_username` for `cdscrobble history`. Or save the token on its own,
readable only by you:

```bash
(umask 077; echo "your-token-here" > ~/.lbtoken)
```

### Last.fm (optional)

Create an API account at https://www.last.fm/api/account/create and add both the
key and the shared secret to the config:

```ini
[general]
lastfm_api_key = YOUR_API_KEY
lastfm_api_secret = YOUR_SHARED_SECRET
```

Then run `cdscrobble lastfm login` to get a session key. It also saves your
username for `cdscrobble history`.

## Usage

```
cdscrobble lookup              # identify CD and print metadata
cdscrobble play                # identify CD, start mpv playback, scrobble
cdscrobble cache <release-mbid>  # cache a release MBID for the current disc
cdscrobble history             # show recent scrobbles (both backends)
cdscrobble history -s lastfm   # show only Last.fm scrobbles
cdscrobble history -s listenbrainz  # show only ListenBrainz scrobbles
cdscrobble queue               # show offline queue status
cdscrobble queue --flush       # attempt to flush the offline queue
cdscrobble control pause        # pause mpv playback
cdscrobble control play         # resume mpv playback
cdscrobble control stop         # stop mpv playback
cdscrobble lastfm login         # mobile auth (no browser needed)
cdscrobble lastfm set-key <key> # manually set session key
```

`lookup`, `play` and `cache` take `-d` (device, default auto-detected). Most commands
take `-v` (verbose). `play` also takes `--no-playing-now` and `--socket`. Run
`cdscrobble <command> --help` for each command's options, or `cdscrobble --version`.

## Config

Copy the sample config to its location (it holds credentials, so keep it private):

```bash
mkdir -p ~/.config/cd-scrobbler
install -m 600 config.sample ~/.config/cd-scrobbler/config
```

cd-scrobbler also tightens the config file and `~/.lbtoken` to owner-only (0600)
whenever it reads them.

Edit `~/.config/cd-scrobbler/config` and set at minimum:

```ini
[general]
listenbrainz_token = your-token-here
```

See `config.sample` in this repo for all available options.

## Features

- Disc ID lookup with MusicBrainz, CD-Text fallback
- **Dual-backend scrobbling** to both ListenBrainz and Last.fm (each independently toggleable)
- Automatic cache for disc ID → release MBID mapping
- 20 MiB read-ahead buffer for scratched/problematic discs
- Direct mpv IPC control (no playerctl/MPRIS dependency)
- Offline queue: failed scrobbles retry on later runs; being offline doesn't lose them
  (Last.fm entries expire after 14 days, since Last.fm rejects older scrobbles)
- `playing_now` cleared when playback ends or is interrupted
- Ctrl+C gracefully scrobbles the current track
- History command: view recent scrobbles from any configured backend
- `lastfm login` command to get a session key (mobile auth, no browser)
- Cache capped at 500 entries (FIFO eviction)
- `play` runs the monitor in the background: releases the prompt, logs to `~/.config/cd-scrobbler/monitor.log`
- Requires pylast 7.1 or newer

## Commands

### `lookup`

Reads the disc ID from the CD drive (the first `/dev/sr*` drive with a disc, unless `-d` or `device` in the config says otherwise), looks it up on MusicBrainz, and prints the release and track listing.

### `play`

Identifies the CD, then starts `mpv` for playback with direct IPC control. Each track
is scrobbled to the configured backends once you've played half of it or 4 minutes,
whichever is shorter; time spent paused doesn't count. Tracks of 30 seconds or less
go to ListenBrainz but not Last.fm, which doesn't accept them. The monitor stops
when playback stops.

The monitor runs in the background, so your terminal prompt is released immediately.
Its output goes to `~/.config/cd-scrobbler/monitor.log`, and errors to
`monitor.err` in the same folder — tail it with:

```bash
tail -f ~/.config/cd-scrobbler/monitor.log
```

### `cache`

Manually associates the disc ID of the current CD with a MusicBrainz release ID. Useful for unofficial releases, self-burned CDs, or any disc not in the MusicBrainz disc database. Once cached, `lookup` and `play` will find it automatically. Accepts a raw MBID or a full MusicBrainz release URL.

```bash
cdscrobble cache b4296301-7ab9-4fa1-a1d7-18647b7f94a4
cdscrobble cache https://musicbrainz.org/release/b4296301-7ab9-4fa1-a1d7-18647b7f94a4
```

### `history`

Shows your recent scrobbles. Defaults to showing both backends; use `-s` to filter:

```bash
cdscrobble history
cdscrobble history -n 25
cdscrobble history -s lastfm
cdscrobble history -s listenbrainz
```

### `queue`

Shows the offline queue status. Use `-v` to see queued entries with timestamps and retry counts. Use `--flush` to attempt submitting any queued scrobbles immediately.

```bash
cdscrobble queue
cdscrobble queue -v
cdscrobble queue --flush
```

### `control`

Pause, resume, or stop mpv playback via the IPC socket. Requires mpv to be running with `--input-ipc-server` (automatic when using `play`). The socket is at
`$XDG_RUNTIME_DIR/cd-scrobbler/mpv.sock` (or `~/.cache/cd-scrobbler/mpv.sock` without
`XDG_RUNTIME_DIR`), unless `mpv_socket` is set in the config.

```bash
cdscrobble control pause
cdscrobble control play
cdscrobble control stop
```

Use `--socket` to specify the socket path if it differs from the default.

### `lastfm`

Manage Last.fm credentials:

```bash
cdscrobble lastfm login    # mobile auth — username + password, no browser
cdscrobble lastfm set-key <key>  # manually enter a session key
```

The login flow uses Last.fm mobile auth: enter your username and password, and the session key is obtained programmatically. No browser or manual copy-paste needed.

Both backends scrobble independently: scrobbling to ListenBrainz doesn't require Last.fm, and vice versa. Both are scrobbled simultaneously when both are configured.

## Dependencies

- `musicbrainzngs` — MusicBrainz API
- `discid` — CD disc ID reading
- `requests` — ListenBrainz API
- `pylast` (7.1+) — Last.fm API
- `mpv` — CD playback with read-ahead buffer (system package)
- `libdiscid` — C library used by `discid` (system package)
- `cd-info` — CD-Text fallback (system package `libcdio` on Fedora, optional)
