"""Music Assistant Browser PA: a browser page that broadcasts to Music Assistant speakers.

Hold to talk (the clip is sent when you release), type a message (spoken by an MA TTS engine), or press a
prerecorded message. Targets: every online speaker, single speakers, or groups from the config. Every route
goes through Music Assistant `players/cmd/play_announcement`, so MA ducks or pauses what is playing, plays the
chime and restores it afterwards. Config: /srv/config/config.json (see config/config.example.json).
"""
import asyncio, hashlib, json, os, secrets, subprocess, tempfile, time
from pathlib import Path

import httpx, jwt
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

CONFIG = Path(os.environ.get("PA_CONFIG", "/srv/config/config.json"))
DATA = Path(os.environ.get("PA_DATA", "/data"))
MA_URL = os.environ.get("MA_URL", "http://homeassistant.local:8095").rstrip("/")
MA_TOKEN = os.environ.get("MA_TOKEN", "")
LAN_BASE = os.environ.get("PA_LAN_BASE", "").rstrip("/")  # how Music Assistant reaches this app, e.g. http://10.0.0.2:8120
CF_TEAM = os.environ.get("CF_ACCESS_TEAM_DOMAIN", "")
CF_AUD = os.environ.get("CF_ACCESS_AUD", "")
CLIP_TTL = 600
PUBLIC_PREFIXES = ("/audio/", "/clips/", "/chimes/", "/manifest.webmanifest", "/icon")

(DATA / "talk").mkdir(parents=True, exist_ok=True)
(DATA / "clips").mkdir(parents=True, exist_ok=True)
app = FastAPI(title="Music Assistant Browser PA")
_jwks = jwt.PyJWKClient(f"https://{CF_TEAM}/cdn-cgi/access/certs", cache_keys=True) if CF_TEAM and CF_AUD else None


def cfg() -> dict:
    return json.loads(CONFIG.read_text()) if CONFIG.exists() else {}


@app.middleware("http")
async def access(request: Request, call_next):
    p = request.url.path
    if _jwks and not p.startswith(PUBLIC_PREFIXES):
        tok = request.headers.get("cf-access-jwt-assertion") or request.cookies.get("CF_Authorization")
        try:
            key = _jwks.get_signing_key_from_jwt(tok).key
            request.state.user = jwt.decode(tok, key, algorithms=["RS256"], audience=CF_AUD).get("email", "")
        except Exception:
            return JSONResponse({"error": "not signed in"}, status_code=401)
    return await call_next(request)


async def ma(command: str, args: dict | None = None):
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(f"{MA_URL}/api", json={"message_id": "1", "command": command, "args": args or {}},
                         headers={"Authorization": f"Bearer {MA_TOKEN}"} if MA_TOKEN else {})
    r.raise_for_status()
    res = r.json() if r.content.strip() else None
    if isinstance(res, dict) and "message_id" in res and "result" in res:
        res = res["result"]
    return res


async def speakers() -> list[dict]:
    c = cfg()
    excl = {x.lower() for x in c.get("exclude_players", [])}
    out = []
    for p in await ma("players/all") or []:
        name = p.get("display_name") or p.get("name") or p["player_id"]
        if name.lower() in excl or p.get("provider") == "sync_group" or str(p["player_id"]).startswith("syncgroup"):
            continue
        out.append({"id": p["player_id"], "name": name, "online": bool(p.get("available"))})
    return sorted(out, key=lambda s: s["name"].lower())


@app.get("/api/state")
async def state():
    c = cfg()
    try:
        sp = await speakers(); err = None
    except Exception as e:
        sp, err = [], f"Music Assistant unreachable: {e}"
    return {"speakers": sp, "groups": c.get("groups", {}), "messages": c.get("messages", []),
            "volume": c.get("volume", 50), "title": c.get("title", "Home PA"), "error": err}


async def resolve(targets: list[str]) -> list[dict]:
    """targets: 'all', 'group:<name>' or player ids. Returns online players, deduplicated."""
    sp = await speakers()
    by_id, by_name = {s["id"]: s for s in sp}, {s["name"].lower(): s for s in sp}
    groups = cfg().get("groups", {})
    picked = {}
    for t in targets:
        if t == "all":
            members = [s for s in sp]
        elif t.startswith("group:"):
            members = [by_name.get(n.lower()) or by_id.get(n) for n in groups.get(t[6:], [])]
        else:
            members = [by_id.get(t)]
        for s in members:
            if s and s["online"]:
                picked[s["id"]] = s
    return list(picked.values())


async def announce(players: list[dict], volume: int, **payload) -> dict:
    c = cfg()
    chime = c.get("chime")  # file name in chimes/, or absent for Music Assistant's own pre-announce
    base = {"pre_announce": c.get("pre_announce", True), "volume_level": volume, **payload}
    if chime and LAN_BASE:
        base["pre_announce_url"] = f"{LAN_BASE}/chimes/{chime}"

    async def one(p):
        try:
            await ma("players/cmd/play_announcement", {"player_id": p["id"], **base})
            return p["name"], "ok"
        except Exception as e:
            return p["name"], f"error: {e}"
    res = dict(await asyncio.gather(*(one(p) for p in players)))
    return {"sent": [k for k, v in res.items() if v == "ok"], "failed": {k: v for k, v in res.items() if v != "ok"}}


def cleanup():
    now = time.time()
    for f in (DATA / "talk").glob("*.mp3"):
        if now - f.stat().st_mtime > CLIP_TTL:
            f.unlink(missing_ok=True)


@app.post("/api/talk")
async def talk(audio: UploadFile = File(...), targets: str = Form(...), volume: int = Form(50)):
    if not LAN_BASE:
        raise HTTPException(500, "PA_LAN_BASE is not set")
    players = await resolve(json.loads(targets))
    if not players:
        raise HTTPException(409, "no online speaker in the selection")
    cleanup()
    token = secrets.token_urlsafe(16)
    out = DATA / "talk" / f"{token}.mp3"
    with tempfile.NamedTemporaryFile(suffix=".webm") as src:
        src.write(await audio.read()); src.flush()
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src.name, "-af",
                            "highpass=f=80,loudnorm=I=-16:TP=-1.5", "-ac", "1", "-ar", "44100", "-b:a", "128k", str(out)],
                           capture_output=True, text=True)
    if r.returncode:
        raise HTTPException(400, f"could not read the recording: {r.stderr[-300:]}")
    return await announce(players, volume, url=f"{LAN_BASE}/audio/{token}.mp3")


@app.post("/api/say")
async def say(body: dict):
    text = (body.get("text") or "").strip()[:400]
    if not text:
        raise HTTPException(400, "empty message")
    players = await resolve(body.get("targets") or [])
    if not players:
        raise HTTPException(409, "no online speaker in the selection")
    c = cfg()
    return await announce(players, int(body.get("volume", c.get("volume", 50))), message=text,
                          tts_engine=c.get("tts_engine"), language=c.get("language", "en"))


async def clip_file(msg: dict) -> Path:
    """A prerecorded message: an mp3 in config `clips_dir` (file), or rendered once with edge-tts and cached."""
    c = cfg()
    if msg.get("file"):
        return Path(c.get("clips_dir", "/srv/config/clips")) / msg["file"]
    voice = msg.get("voice") or c.get("clip_voice", "en-GB-RyanNeural")
    h = hashlib.sha1(f"{voice}|{msg['text']}".encode()).hexdigest()[:16]
    f = DATA / "clips" / f"{h}.mp3"
    if not f.exists():
        import edge_tts
        await edge_tts.Communicate(msg["text"], voice).save(str(f))
    return f


@app.post("/api/play")
async def play(body: dict):
    msg = next((m for m in cfg().get("messages", []) if m["id"] == body.get("id")), None)
    if not msg:
        raise HTTPException(404, "unknown message")
    players = await resolve(body.get("targets") or [])
    if not players:
        raise HTTPException(409, "no online speaker in the selection")
    f = await clip_file(msg)
    return await announce(players, int(body.get("volume", cfg().get("volume", 50))),
                          url=f"{LAN_BASE}/clips/{'lib' if msg.get('file') else 'cache'}/{f.name}")


@app.get("/audio/{name}")
def audio(name: str):
    f = DATA / "talk" / Path(name).name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="audio/mpeg")


@app.get("/clips/{folder}/{name}")
def clips(folder: str, name: str):
    root = DATA / "clips" if folder == "cache" else Path(cfg().get("clips_dir", "/srv/config/clips"))
    f = root / Path(name).name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="audio/mpeg" if f.suffix == ".mp3" else "audio/wav")


@app.get("/chimes/{name}")
def chimes(name: str):
    for root in (Path("/srv/config/chimes"), Path(__file__).parent.parent / "chimes"):
        f = root / Path(name).name
        if f.exists():
            return FileResponse(f, media_type="audio/wav" if f.suffix == ".wav" else "audio/mpeg")
    raise HTTPException(404)


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
