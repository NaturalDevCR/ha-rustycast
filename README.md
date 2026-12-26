# RustyCast for Home Assistant

See and control the stations of a [RustyCast](https://github.com/NaturalDevCR/RustyCast) server in Home Assistant, and play them on any media player.

Changes arrive at once through a permanent connection. The integration asks nobody but your own server.

- A **media player** for each station: title, artist, cover, position, volume, pause, next track, playlist and sound preset
- **Moods**: limit a station to the playlists of a mood
- **Playlists**: turn them on and off, or play one instead of the program for some time
- **Sensors** for listeners, mood, playlist, next track, and problems
- **Repairs** when somebody has to do something on the server, such as a full disk
- All stations in the **media browser**, for every player that Home Assistant knows

## Requirements

- Home Assistant 2026.10 or later
- RustyCast 0.4.0 or later, reachable from Home Assistant

## Installation

### HACS

1. Open HACS, and **Custom repositories** in the menu.
2. Add `https://github.com/NaturalDevCR/ha-rustycast` with the type **Integration**.
3. Install **RustyCast** and restart Home Assistant.

### By hand

Copy the folder `custom_components/rustycast` into the folder `custom_components` of your Home Assistant configuration, and restart.

## Setup

1. In RustyCast, open **Administration** and create an API key with the role **Operator**. With the role **Viewer**, Home Assistant shows everything but controls nothing.
2. In Home Assistant, open **Settings → Devices & services**. A server in the same network appears there by itself. Otherwise choose **Add integration → RustyCast**.
3. Enter the key, and the address if the server was not found, for example `http://192.168.1.20:8000`.

Other media players use the same address to play the stations. It should therefore work in your whole network.

To change the address or the key later, open the menu of the server and choose **Reconfigure**. If the key stops working, Home Assistant asks for a new one.

## What you get

There is a device for the server and one for each station. Stations, playlists and moods appear and disappear together with those in RustyCast.

| Entity | Meaning |
|---|---|
| Media player | The station. All controls affect everybody who listens |
| Select **Mood** | Uses only the playlists of a mood, and those without any. Only if there are playlists with moods |
| One switch for each playlist | Turns it on or off until somebody changes it again |
| Sensor **Listeners** | How many are listening now |
| Sensor **Active mood** | For automations and history |
| Sensor **Current playlist** | Where the current track comes from |
| Sensor **Next track** | The expected one. It can still change |
| Binary sensor **Problem** | On if the station is silent, and nobody paused it and it has no closing hours |
| Sensor **Alerts** | How many problems the server reports, with a list in its attributes |

### Media player

- **Source** is the program, or a playlist that plays instead of it. The program continues when you choose `program`.
- **Sound mode** is the sound preset of the station. While a playlist with its own preset plays, the attribute `playlist_sound_mode` shows it.
- During closing hours, the state is *paused* and the attribute `closed` is true.

### Actions

A change is heard when the current track ends. With `now: true`, the track is skipped and the change is heard at once.

| Action | Fields |
|---|---|
| `rustycast.play_playlist` | `playlist`; `duration` from one minute to seven days, optional; `now`, optional |
| `rustycast.set_mood` | `mood`, or nothing for all moods; `now`, optional |

## Examples

Quiet music in the evening:

```yaml
triggers:
  - trigger: time
    at: "20:00:00"
actions:
  - action: rustycast.set_mood
    target:
      entity_id: media_player.garden
    data:
      mood: Calm
```

One hour of another playlist, at once:

```yaml
actions:
  - action: rustycast.play_playlist
    target:
      entity_id: media_player.garden
    data:
      playlist: Party
      duration: "01:00:00"
      now: true
```

A message when a station is silent for two minutes:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.garden_problem
    to: "on"
    for: "00:02:00"
actions:
  - action: notify.send_message
    target:
      entity_id: notify.phone
    data:
      message: The station Garden is silent.
```

## Playing a station

Open **Media**, then **RustyCast**, and choose a station and the player. If the station has several formats, open it to choose one.

In an automation, use `media_player.play_media` and pick the station in the visual editor.

## Good to know

- **Volume** is that of the station, for all listeners. To change it in one place, use the volume of the player there.
- **HTTPS:** if you open Home Assistant with `https://` and RustyCast has an `http://` address, the browser refuses to play the station in its own tab. Other players are not affected. A reverse proxy with a certificate for RustyCast solves it.
- **Several rooms in sync:** use [Snapcast](https://github.com/badaix/snapcast), which RustyCast supports directly. Players that start the same station one by one are never exactly together.
- Queue, song requests, music library and administration stay in the panel of RustyCast.

## Problems

- **The server is not found by itself.** Discovery only works within one network, and not in a container without access to it. Enter the address by hand.
- **Everything is unavailable.** Home Assistant cannot reach the server. It tries again by itself, at least once per minute.
- **There is no control.** The key has the role *Viewer*. Create one with the role *Operator*.

For an error report, download the diagnostics from the menu of the server. They contain neither keys nor addresses, but names of stations, playlists and tracks.

## Removal

Open the menu of the server under **Settings → Devices & services → RustyCast** and choose **Delete**. Then remove the integration in HACS, and delete the API key in RustyCast.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy custom_components/rustycast
.venv/bin/pytest
```

The tests run against a small simulated server in `tests/fake.py`.

## License

[MIT](LICENSE)
