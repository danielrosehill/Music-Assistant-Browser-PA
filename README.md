# Music Assistant Browser PA

A whole-house PA in a browser page, built on [Music Assistant](https://music-assistant.io). Pick where it goes
(everywhere, a group, or single speakers), then:

- **Hold to talk**: speak while you hold the button (or Space); it plays when you let go.
- **Say**: type a message, spoken by a Music Assistant TTS engine.
- **Messages**: one-press prerecorded announcements (rendered once with edge-tts and cached, or your own mp3s).

Every route uses Music Assistant's `players/cmd/play_announcement`, so MA plays the chime, ducks or pauses the music, and
restores it afterwards. Nothing streams through an unknown source: MA fetches a short-lived mp3 from this app.

Live streaming while you talk is not in v1: hold-to-talk sends the clip on release (about 1-3 s to the speakers).

## Run

```bash
cp config/config.example.json config/config.json   # speakers, groups, messages
cat > .env <<'X'
MA_TOKEN=<Music Assistant long-lived token>
MA_URL=http://<ma-host>:8095
PA_LAN_BASE=http://<this-host>:8120   # how Music Assistant reaches this app
X
docker compose up -d --build
```

The microphone needs HTTPS (browsers block it on plain http, except on `localhost`): put the page behind a
reverse proxy or a Cloudflare Tunnel. With Cloudflare Access, set `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD` and
the app checks the Access JWT itself; `/audio/`, `/clips/` and `/chimes/` stay open so Music Assistant can fetch them
(the talk clips have random names and are deleted after 10 minutes).

To open it from Home Assistant's sidebar, add a webpage dashboard (Settings, Dashboards, Add, Webpage) with the
page's URL.

## Config (`config/config.json`)

| Key | Meaning |
|---|---|
| `groups` | `{"Name": ["player name or id", ...]}`; shown as chips next to Everywhere |
| `exclude_players` | player names never shown (servers, local outputs). Sync groups are always hidden; use `groups` |
| `messages` | `{id, category, label, text}` (rendered with `clip_voice` via edge-tts) or `{..., file}` (mp3 in `config/clips/`) |
| `tts_engine` | uid for typed messages, from MA `players/tts_engines` |
| `chime` | file in `chimes/` (or `config/chimes/`) played before each announcement; leave it out to use MA's own chime |
| `volume` | default announcement volume, 0-100 |

## License

MIT
