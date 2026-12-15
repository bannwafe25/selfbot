from selfbot.methods.format import ce
import asyncio
import contextlib
import os
import re
import shutil
import tempfile

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler
from selfbot.module import Module

async def _music_cb_filter(flt, event):
    """Filter callback music: handle bytes data + hanya akun utama."""
    from pyrogram.types import CallbackQuery
    if not isinstance(event, CallbackQuery):
        return False
    data = event.data if isinstance(event.data, str) else (event.data or b"").decode()
    return bool(re.match(r"^music:(stop|skip|close|qclose|playnow:\d+)$", data))


MUSIC_PATTERN = re.compile(
    r"^(?:play|vplay|stop|skip|pause|resume|replay|volume|joinvc|rejoin|end|stream|radio)(?:\s+([\s\S]+))?$",
    re.IGNORECASE,
)

# ── Cache hasil search (port ArcMusic: search:<query> TTL) ──
_SEARCH_CACHE = {}  # query.lower() -> (timestamp, (vid, title, author))
_SEARCH_TTL = 6 * 3600


def _yt_search_cached(query: str):
    key = query.strip().lower()
    hit = _SEARCH_CACHE.get(key)
    import time as _t
    if hit and _t.time() - hit[0] < _SEARCH_TTL:
        return hit[1]
    res = _yt_search(query)
    if res:
        if len(_SEARCH_CACHE) > 500:
            _SEARCH_CACHE.clear()
        _SEARCH_CACHE[key] = (_t.time(), res)
    return res

YT_SEARCH_URL = "https://www.youtube.com/results"


def _clean(s: str) -> str:
    """Bersihkan sisa JSON escape dari hasil scraping YouTube."""
    s = s.encode().decode("unicode_escape", "ignore")
    for junk in ('","navigationEndpoint', '{"', '\\u0026'):
        if junk in s:
            s = s.split(junk)[0]
    return s.strip()


def _yt_search(query: str) -> tuple[str, str, str] | None:
    """Cari video di YouTube via yt-search-python (BillaSpace), fallback py_yt + scrape."""
    try:
        from youtubesearchpython import VideosSearch

        results = VideosSearch(query, limit=1).next()
        if results and results.get("result"):
            r0 = results["result"][0]
            vid = r0.get("id")
            if vid:
                return vid, r0.get("title", ""), (r0.get("channel") or {}).get("name", "")
    except Exception:
        pass

    try:
        from py_yt import VideosSearch as PyYtSearch

        results = PyYtSearch(query, limit=1).result()
        if results and results.get("result"):
            r0 = results["result"][0]
            vid = r0.get("id")
            if vid:
                return vid, r0.get("title", ""), (r0.get("channel") or {}).get("name", "")
    except Exception:
        pass

    import urllib.parse
    import urllib.request

    url = f"{YT_SEARCH_URL}?q={urllib.parse.quote(query)}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        html_text = r.read().decode("utf-8", "ignore")

    m = re.search(
        r'"videoRenderer":\{"videoId":"(.{11})".*?"title":\{"runs":\[\{"text":"(.*?)"\}\].*?"ownerText":\{"runs":\[\{"text":"(.*?)"\}\]',
        html_text,
    )
    if not m:
        return None
    return m.group(1), _clean(m.group(2)), _clean(m.group(3))


def _cookie_files() -> list[str]:
    """Kumpulkan semua cookies*.txt di $APP_DIR; sinkronkan COOKIES_LINK remote (port ArcMusic)."""
    import glob
    import time as _t
    import urllib.request

    app_dir = os.path.expanduser("~/apps/selfbot")
    remote = os.path.join(app_dir, "cookies_remote.txt")
    link = os.getenv("COOKIES_LINK")
    if link:
        with contextlib.suppress(Exception):
            stale = not os.path.exists(remote) or _t.time() - os.path.getmtime(remote) > 12 * 3600
            if stale:
                req = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    body = r.read().decode("utf-8", "ignore")
                if "# Netscape HTTP Cookie File" in body:
                    with open(remote, "w") as f:
                        f.write(body)
    files = sorted(glob.glob(os.path.join(app_dir, "cookies*.txt")))
    return files


def _ytdlp_download(video_id: str, dest: str, video: bool) -> None:
    """Download via yt-dlp (butuh deno runtime buat challenge solver YouTube)."""
    import shutil
    import subprocess

    ytdlp = os.path.expanduser("~/apps/selfbot/.venv/bin/yt-dlp")
    if not os.path.exists(ytdlp):
        ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        raise RuntimeError("yt-dlp gak ada")

    deno = os.path.expanduser("~/.deno/bin")
    env = dict(os.environ)
    env.setdefault("HOME", os.path.expanduser("~"))  # systemd gak set HOME → config yt-dlp gak kebaca → 403
    if os.path.isdir(deno):
        env["PATH"] = deno + os.pathsep + env.get("PATH", "")

    fmt = (
        "(bestvideo[height<=?720][ext=mp4]+bestaudio/best[height<=?720])/best"
        if video
        else "bestaudio[ext=m4a]/bestaudio/best"
    )
    cookie_files = _cookie_files() or [os.path.expanduser("~/apps/selfbot/cookies.txt")]
    # 403 intermiten: tiap attempt pakai client beda + rotasi cookies; kalau 403, retry tanpa cache yt-dlp
    client_sets = [
        [],  # default yt-dlp (tv ladder)
        ["--extractor-args", "youtube:player_client=mweb,web"],
        ["--extractor-args", "youtube:player_client=tv_samsung"],
        ["--extractor-args", "youtube:player_client=web_embedded,web_safari"],
    ]
    last_err = None
    for i, extra in enumerate(client_sets):
        cf = cookie_files[i % len(cookie_files)]
        cookie_args = ["--cookies", cf] if os.path.exists(cf) else ["--no-cookies"]
        no_cache = bool(last_err) and ("403" in str(last_err) or "forbidden" in str(last_err).lower())
        # aria2c 16 koneksi kalau terpasang; kalau gak ada → fragment native -N 8
        if shutil.which("aria2c"):
            dl_args = [
                "--external-downloader", "aria2c",
                "--external-downloader-args", "aria2c:--max-connection-per-server=16;--split=16;--min-split-size=1M;--auto-file-renaming=false;--allow-overwrite=true;--summary-interval=0",
            ]
        else:
            dl_args = ["-N", "8"]
        cmd = [
            ytdlp, *cookie_args, "-f", fmt, "--no-playlist", "--geo-bypass",
            "--no-warnings", "--quiet", *dl_args, "-o", dest,
            *extra,
            *(["--no-cache-dir"] if no_cache else []),
            f"https://www.youtube.com/watch?v={video_id}",
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
        except subprocess.TimeoutExpired as e:
            last_err = e
            continue
        if os.path.exists(dest) and os.path.getsize(dest) >= 10000:
            return
        last_err = RuntimeError(f"yt-dlp gagal: {(r.stderr or r.stdout or 'kosong')[-150:]}")
        if "unavailable" in str(last_err).lower() or "Sign in" in str(last_err):
            raise last_err  # video mati / bot-check: retry gak ngebantu
    raise last_err or RuntimeError("yt-dlp gagal")


ARCMUSIC_BASE = "https://api.arcmusic.fun"

# Link platform non-YouTube yang didukung Arc (download sinkron)
PLAT_URL_RE = re.compile(
    r"^https?://(?:open\.spotify\.com/track/|soundcloud\.com/|www\.jiosaavn\.com/song/)[\w\-./?=&%]+",
    re.IGNORECASE,
)

_PLAT_RESOLVED = {}  # link -> (name, cdn)


def _plat_split(video_id: str):
    """'plat:spotify:https://...' → ('spotify', 'https://...'); None kalau bukan."""
    if not video_id.startswith("plat:"):
        return None
    rest = video_id[len("plat:"):]
    platform, _, link = rest.partition(":")
    return platform, link


def _arc_platform_resolve(link: str):
    """Resolve link platform non-YouTube via Arc → (nama, cdn_url). Sinkron."""
    if link in _PLAT_RESOLVED:
        return _PLAT_RESOLVED[link]
    if "spotify.com" in link:
        path, params = "/spotify/download", {"link": link}
    elif "soundcloud.com" in link:
        path, params = "/soundcloud/download", {"query": link}
    elif "jiosaavn.com" in link:
        path, params = "/jiosaavn/download", {"query": link}
    else:
        raise RuntimeError(f"platform gak didukung: {link[:60]}")
    data = _arc_request(path, params, timeout=60)
    res = data.get("result") or data  # soundcloud bungkus 'result', spotify tidak
    cdn = res.get("cdn")
    name = res.get("song_name") or res.get("name") or res.get("title") or link
    if not cdn:
        raise RuntimeError("arc: cdn kosong (platform)")
    _PLAT_RESOLVED[link] = (str(name), cdn)
    return _PLAT_RESOLVED[link]


def _arc_request(path: str, params: dict, timeout: int = 30) -> dict:
    """GET JSON dari Arc API; raise RuntimeError kalau gagal."""
    import json
    import urllib.parse
    import urllib.request

    key = os.getenv("ARCMUSIC_API_KEY")
    if not key:
        raise RuntimeError("ARCMUSIC_API_KEY kosong")
    url = f"{ARCMUSIC_BASE}{path}?" + urllib.parse.urlencode(
        {**params, "api_key": key}
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _http_download(url: str, dest: str) -> None:
    """Download file HTTP langsung ke dest."""
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
    if os.path.getsize(dest) < 10000:
        raise RuntimeError(f"arc file kecil: {os.path.getsize(dest)} bytes")


def _arc_resolve_cdn(video_id: str, video: bool) -> str:
    """Mulai job Arc → poll sampai done → balikin URL cdn."""
    import time

    data = _arc_request(
        "/youtube/v2/download",
        {"query": video_id, "isVideo": "true" if video else "false"},
    )
    res = data.get("result") or {}
    cdn = res.get("cdn")
    job_id = data.get("job_id")
    deadline = time.time() + 90
    while cdn is None and job_id:
        if time.time() > deadline:
            raise RuntimeError("arc: job timeout")
        time.sleep(3)
        job = (_arc_request("/youtube/jobStatus", {"job_id": job_id}) or {}).get("job") or {}
        if job.get("status") == "done":
            cdn = (job.get("result") or {}).get("cdn")
        elif job.get("status") == "error":
            raise RuntimeError(f"arc job error: {str(job.get('error'))[:120]}")
    if not cdn:
        raise RuntimeError("arc: cdn kosong")
    return cdn


def _tg_cdn_parts(cdn: str):
    """t.me/<user>/<id> → (username, msg_id); None kalau bukan t.me."""
    import re as _re

    m = _re.match(r"https?://t\.me/([\w]+)/(\d+)", cdn)
    return (m.group(1), int(m.group(2))) if m else None


async def _download_media(video_id: str, dest: str, video: bool, app=None) -> None:
    """Download: file TG (reply) / API Arc / yt-dlp — semua error dikumpulin (verbose).

    cdn Arc bisa link t.me — diambil via akun userbot (app)."""
    import time as _time

    _t0 = _time.time()
    # File Telegram: vid = 'tg:{chat_id}:{msg_id}' → langsung dari pesan TG
    if video_id.startswith("tg:"):
        if app is None:
            raise RuntimeError("file TG butuh client akun utama")
        _, cid_s, mid_s = video_id.split(":", 2)
        msgs = await app.get_messages(int(cid_s), message_ids=int(mid_s))
        if not msgs:
            raise RuntimeError("pesan TG tidak ditemukan")
        path = await app.download_media(msgs, file_name=dest)
        if not path or os.path.getsize(dest) < 10000:
            raise RuntimeError("download file TG gagal/kekecilan")
        __import__("logging").getLogger("music").info(
            f"tg file OK: {_time.time()-_t0:.1f}s, {os.path.getsize(dest)/1e6:.2f}MB"
        )
        return
    errs: list[str] = []
    plat = _plat_split(video_id)
    if plat:
        # non-YouTube via Arc sinkron (spotify/soundcloud/jiosaavn)
        platform, link = plat
        try:
            name, cdn = await asyncio.to_thread(_arc_platform_resolve, link)
            tg = _tg_cdn_parts(cdn)
            if tg:
                if app is None:
                    raise RuntimeError("arc cdn t.me tapi app client tidak ada")
                username, mid = tg
                msgs = await app.get_messages(username, message_ids=mid)
                if not msgs:
                    raise RuntimeError("arc: pesan t.me tidak ditemukan")
                path = await app.download_media(msgs, file_name=dest)
                if not path or os.path.getsize(dest) < 10000:
                    raise RuntimeError("arc: download t.me gagal/kekecilan")
            else:
                await asyncio.to_thread(_http_download, cdn, dest)
            __import__("logging").getLogger("music").info(
                f"arc {platform} OK: {_time.time()-_t0:.1f}s, {os.path.getsize(dest)/1e6:.2f}MB, {name[:40]}"
            )
            return
        except Exception as e:
            raise RuntimeError(f"arc platform gagal: {e}") from e
    try:
        cdn = await asyncio.to_thread(_arc_resolve_cdn, video_id, video)
        tg = _tg_cdn_parts(cdn)
        if tg:
            if app is None:
                raise RuntimeError("arc cdn t.me tapi app client tidak ada")
            username, mid = tg
            msgs = await app.get_messages(username, message_ids=mid)
            if not msgs:
                raise RuntimeError("arc: pesan t.me tidak ditemukan")
            path = await app.download_media(msgs, file_name=dest)
            if not path or os.path.getsize(dest) < 10000:
                raise RuntimeError("arc: download t.me gagal/kekecilan")
            self_log = __import__("logging").getLogger("music")
            self_log.info(
                f"arc OK via t.me: {_time.time()-_t0:.1f}s, {os.path.getsize(dest)/1e6:.2f}MB"
            )
            return
        await asyncio.to_thread(_http_download, cdn, dest)
        self_log = __import__("logging").getLogger("music")
        self_log.info(
            f"arc OK via cdn: {_time.time()-_t0:.1f}s, {os.path.getsize(dest)/1e6:.2f}MB"
        )
        return
    except Exception as e:
        errs.append(f"arc: {e!r}")
        with contextlib.suppress(Exception):
            __import__("logging").getLogger("music").warning(f"arc gagal: {e!r}")
    try:
        await asyncio.to_thread(_ytdlp_download, video_id, dest, video)
        return
    except Exception as e:
        errs.append(f"yt-dlp: {e!r}")
    raise RuntimeError(" | ".join(errs) or "download gagal")



class Music(Module):
    """Music VC module — arsitektur ala AloneMusic (event-driven StreamEnded,
    tombol kontrol lengkap, replay, autoend) dengan engine Arc API.

    Command (tanpa prefix, di grup):
        play <judul> / vplay <judul> | skip | stop | pause | resume
        replay | volume <1-200> | joinvc [@grup] | rejoin
    """

    name = "Music Assistant"
    cmds = "play|vplay <judul> | skip | stop | pause | resume | replay | volume | joinvc | rejoin"
    desc = {
        "play <judul>": "Assistant join VC & putar AUDIO.",
        "vplay <judul>": "Assistant join VC & putar VIDEO.",
        "pause / resume": "Jeda / lanjut playback.",
        "replay": "Ulangi lagu dari awal.",
        "skip": "Lewati lagu.",
        "stop": "Stop & assistant keluar VC.",
        "volume <n>": "Set volume 1–200.",
        "e.g.": "play melukis senja",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.call = None
        self.current_chat = None
        self.queues = {}      # chat_id -> list of info dict (index 0 = now playing)
        self.np_msgs = {}     # chat_id -> kartu Now Playing terakhir (Message bot)
        self._update_hooked = False

    # ── state helpers ──────────────────────────────────────────

    def _queue(self, chat_id):
        return self.queues.setdefault(chat_id, []) if chat_id else []

    @staticmethod
    def _cleanup(dest):
        if not dest:
            return
        with contextlib.suppress(Exception):
            d = os.path.dirname(dest)
            if "music_" in os.path.basename(d):
                shutil.rmtree(d, ignore_errors=True)

    async def _get_call(self):
        if getattr(self.client, "assistant", None) is None:
            raise RuntimeError("Session assistant belum tersedia.")
        if self.call is None:
            from pytgcalls import PyTgCalls
            from pytgcalls import types as _ptypes

            self.call = PyTgCalls(self.client.assistant)

            @self.call.on_update()
            async def _on_update(_, update: _ptypes.Update):
                await self._on_call_update(update)

            await self.call.start()
        return self.call

    async def _on_call_update(self, update):
        """Event-driven ala AloneMusic.decorators: StreamEnded → next, ChatUpdate → stop."""
        try:
            from pytgcalls import types as _ptypes

            if isinstance(update, _ptypes.StreamEnded):
                chat_id = update.chat_id
                q = self._queue(chat_id)
                if not q or self.current_chat != chat_id:
                    return
                popped = q.pop(0)
                self._cleanup(popped.get("dest"))
                if q:
                    asyncio.ensure_future(self._play_item(None, chat_id, q[0]))
                    return
                # Queue habis → autoend (AloneMusic: leave + pesan)
                await self._leave(chat_id, announce=True)
            elif isinstance(update, _ptypes.ChatUpdate):
                if update.status in (
                    _ptypes.ChatUpdate.Status.KICKED,
                    _ptypes.ChatUpdate.Status.LEFT_GROUP,
                    _ptypes.ChatUpdate.Status.CLOSED_VOICE_CHAT,
                ):
                    self.queues.pop(update.chat_id, None)
                    if self.current_chat == update.chat_id:
                        self.current_chat = None
                    await self._delete_now_playing(update.chat_id)
        except Exception as e:
            self.logger.warning(f"music update handler: {e!r}")

    # ── putar item ─────────────────────────────────────────────

    async def _play_item(self, event, chat_id, info):
        vid = info["vid"]
        is_video = info.get("is_video", False)
        dest = info.get("dest")
        if not dest or not os.path.exists(dest):
            tmp_dir = tempfile.mkdtemp(prefix="music_")
            safe = vid.replace(":", "_").replace("/", "_")
            dest = os.path.join(tmp_dir, f"{safe}.{'mp4' if is_video else 'm4a'}")
            if event is not None:
                await self._status(event, "<emoji id='5231012545799666522'>⏳</emoji>", revoke=2)
            try:
                await _download_media(vid, dest, is_video, self.client.app)
            except Exception as e:
                self.logger.warning(f"download gagal ({info.get('title')}): {e!r}")
                await self._status(event, f"Download gagal: <code>{e}</code>", revoke=3)
                q = self._queue(chat_id)
                with contextlib.suppress(Exception):
                    if q and q[0] is info:
                        q.pop(0)
                    if q:
                        await self._play_item(None, chat_id, q[0])
                    else:
                        await self._leave(chat_id)
                return
            if not is_video:
                audio_dest = os.path.join(tmp_dir, f"{safe}_a.m4a")
                with contextlib.suppress(Exception):
                    proc = await asyncio.create_subprocess_exec(
                        "ffmpeg", "-y", "-i", dest, "-vn", "-acodec", "copy", audio_dest,
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                    await proc.wait()
                    if os.path.exists(audio_dest) and os.path.getsize(audio_dest) > 10000:
                        with contextlib.suppress(Exception):
                            os.remove(dest)
                        dest = audio_dest
            info["dest"] = dest

        try:
            call = await self._get_call()
            await call.play(chat_id, self._build_stream(dest, is_video))
        except Exception as e:
            self.logger.warning(f"pytgcalls gagal ({info.get('title')}): {e!r}")
            await self._status(event, f"PyTgCalls: <code>{e}</code>", revoke=3)
            q = self._queue(chat_id)
            with contextlib.suppress(Exception):
                if q and q[0] is info:
                    q.pop(0)
                if q:
                    await self._play_item(None, chat_id, q[0])
                else:
                    await self._leave(chat_id)
            return

        self.current_chat = chat_id
        if not info.get("dur") or info.get("dur") == "-":
            info["dur"] = await self._ffprobe_dur(dest)
        q = self._queue(chat_id)
        if q and q[0] is info:
            q[0] = info
        await self._send_np_card(event, chat_id, info)

    async def _leave(self, chat_id, announce: bool = False):
        with contextlib.suppress(Exception):
            call = await self._get_call()
            await call.leave_call(chat_id)
        self.queues.pop(chat_id, None)
        if self.current_chat == chat_id:
            self.current_chat = None
        await self._delete_now_playing(chat_id)
        if announce:
            with contextlib.suppress(Exception):
                await self.client.app.send_message(
                    chat_id, "🎵 <b>Queue habis</b> — assistant keluar VC.")

    # ── helpers kecil ──────────────────────────────────────────

    async def _status(self, event, text, revoke=2):
        if event is None:
            if self.current_chat:
                with contextlib.suppress(Exception):
                    sent = await self.client.app.send_message(self.current_chat, text)
                    if revoke and sent:
                        await asyncio.sleep(revoke)
                        with contextlib.suppress(Exception):
                            await sent.delete()
            return None
        with contextlib.suppress(Exception):
            edited = await event.edit_text(text)
            if revoke and edited:
                await asyncio.sleep(revoke)
                with contextlib.suppress(Exception):
                    await edited.delete()
            return edited
        with contextlib.suppress(Exception):
            cid = getattr(getattr(event, "chat", None), "id", None)
            if cid:
                sent = await self.client.app.send_message(cid, text)
                if revoke and sent:
                    await asyncio.sleep(revoke)
                    with contextlib.suppress(Exception):
                        await sent.delete()
        return None

    def _resolve_chat(self, event):
        t = str(getattr(event.chat, "type", "")).lower()
        if "group" in t or "channel" in t or "supergroup" in t:
            return event.chat.id
        raise RuntimeError("Command harus dari dalam grup (play @grup <judul> dari DM)")

    @staticmethod
    async def _ffprobe_dur(dest):
        try:
            proc = await asyncio.create_subprocess_exec(
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "csv=p=0", dest,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await proc.communicate()
            dur_s = int(float(out.decode().strip() or 0))
            return f"{dur_s // 60}:{dur_s % 60:02d}" if dur_s else "-"
        except Exception:
            return "-"

    @staticmethod
    def _build_stream(dest, video):
        from pytgcalls.types import MediaStream

        if video:
            from pytgcalls.types.stream import video_quality as _vq

            return MediaStream(
                dest,
                audio_flags=MediaStream.Flags.REQUIRED,
                video_flags=MediaStream.Flags.REQUIRED,
                video_parameters=_vq.VideoQuality.SD_480p,
                ffmpeg_parameters="-preset ultrafast -tune zerolatency",
            )
        return MediaStream(
            dest,
            audio_flags=MediaStream.Flags.REQUIRED,
            video_flags=MediaStream.Flags.IGNORE,
        )

    async def _silent_stream(self):
        path = "/tmp/music_silent.mp3"
        if not os.path.exists(path) or os.path.getsize(path) < 1000:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                "-t", "3600", "-b:a", "32k", path,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await proc.wait()
        return self._build_stream(path, False)

    # ── kartu (rich gaya lama + fallback) ──────────────────────

    def _np_text(self, info, chat_id):
        return (
            "<b>♪ Now Playing</b>\n"
            f"<blockquote><b>{info.get('title', '?')}</b>\n"
            f"⏱ {info.get('dur', '-')}  •  {info.get('author', '-')}\n"
            f"🎧 {'Video' if info.get('is_video') else 'Audio'}</blockquote>"
        )

    async def _send_np_card(self, event, chat_id, info):
        await self._delete_now_playing(chat_id)
        rich_done = False
        try:
            import richpyro as rp
            from pyrogram.enums import ButtonStyle as _BS

            trows = [
                [rp.table_cell([ce("emo_klip", "🎵"), " Title"], align="left"),
                 rp.table_cell(info.get("title", "?"), align="left")],
                [rp.table_cell([ce("emo_uptime", "⏱"), " Duration"], align="left"),
                 rp.table_cell(info.get("dur", "-"), align="left")],
                [rp.table_cell([ce("emo_profil", "👤"), " Channel"], align="left"),
                 rp.table_cell(info.get("author", "-"), align="left")],
                [rp.table_cell([ce("emo_mode", "⚙️"), " Mode"], align="left"),
                 rp.table_cell("Video" if info.get("is_video") else "Audio", align="left")],
            ]
            blocks = [
                rp.heading([ce("emo_now", "🎙"), " ", rp.bold("Now Playing")], size=2),
                rp.table(trows, bordered=True, striped=True, compact=False),
                rp.buttons(
                    rp.btn("▶️", callback_data=b"music:resume", style=_BS.SUCCESS),
                    rp.btn("⏸", callback_data=b"music:pause", style=_BS.SUCCESS),
                    rp.btn("↻", callback_data=b"music:replay", style=_BS.SUCCESS),
                    rp.btn("⏭", callback_data=b"music:skip", style=_BS.SUCCESS),
                    rp.btn("⏹", callback_data=b"music:stop", style=_BS.DANGER),
                    rp.btn([ce("emo_tutup", "❌")], callback_data=b"music:close", style=_BS.DANGER),
                ),
            ]
            rich_done = await self.send_rich_blocks(
                event, blocks, query_prefix="music", chat_id=chat_id
            )
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"music rich failed: {e!r}")

        if rich_done:
            if event is not None:
                with contextlib.suppress(Exception):
                    await event.delete()
            return

        try:
            from pyrogram.types import InlineKeyboardButton as _IKB, InlineKeyboardMarkup as _IKM

            kb = _IKM([
                [_IKB("▶️", callback_data="music:resume"),
                 _IKB("⏸", callback_data="music:pause"),
                 _IKB("↻", callback_data="music:replay"),
                 _IKB("⏭", callback_data="music:skip"),
                 _IKB("⏹", callback_data="music:stop")],
                [_IKB("✕ Tutup", callback_data="music:close")],
            ])
            snd = self.client.bot
            target = chat_id if event is None else event.chat.id
            _vid = info.get("vid", "")
            _thumb = None if _vid.startswith(("tg:", "plat:")) else f"https://i.ytimg.com/vi/{_vid}/hqdefault.jpg"
            if _thumb and _thumb.startswith("https://i.ytimg.com"):
                sent = await snd.send_photo(target, _thumb, caption=self._np_text(info, chat_id), reply_markup=kb)
            else:
                sent = await snd.send_message(target, self._np_text(info, chat_id), reply_markup=kb)
            self.np_msgs[chat_id] = sent
            if event is not None:
                with contextlib.suppress(Exception):
                    await event.delete()
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"music card failed: {e!r}")

    async def _delete_now_playing(self, chat_id=None):
        msg = self.np_msgs.pop(chat_id, None) if chat_id else None
        if msg and chat_id:
            with contextlib.suppress(Exception):
                await self.client.app.delete_messages(chat_id, [msg.id], revoke=True)

    # ── handler command ────────────────────────────────────────

    @handler(filters.regex(MUSIC_PATTERN), 1)
    async def on_message_out(self, event: Message) -> None:
        text = self.message_text(event).strip()
        m = MUSIC_PATTERN.match(text)
        if not m:
            return
        action = text.split()[0].lower()
        query = (m.group(1) or "").strip()
        if action in ("skip", "stop", "pause", "resume", "replay"):
            return await self._handle_control(event, action)
        if action == "volume":
            return await self._handle_volume(event, query)
        if action == "joinvc":
            return await self._handle_joinvc(event, query)
        if action == "rejoin":
            return await self._handle_rejoin(event)
        if action in ("play", "vplay"):
            return await self._handle_play(event, action, query)

    async def _handle_control(self, event, action):
        chat_id = self.current_chat
        if chat_id is None:
            with contextlib.suppress(Exception):
                chat_id = self._resolve_chat(event)
        q = self._queue(chat_id) if chat_id else []
        if not q or self.current_chat != chat_id:
            return await self._status(event, "<code>Gak ada lagu yang diputar.</code>", revoke=2)
        try:
            call = await self._get_call()
        except Exception as e:
            return await self._status(event, f"PyTgCalls: <code>{e}</code>", revoke=3)

        if action == "skip":
            popped = q.pop(0)
            self._cleanup(popped.get("dest"))
            if not q:
                await self._leave(chat_id)
                await self._status(event, "⏭ <b>Skipped</b> — queue habis, assistant keluar.", revoke=3)
                return
            await self._status(event, "⏭ <b>Skipped</b>", revoke=2)
            await self._play_item(None, chat_id, q[0])
        elif action == "stop":
            for item in q:
                self._cleanup(item.get("dest"))
            await self._leave(chat_id)
            await self._status(event, "⏹ <b>Stopped</b> — assistant keluar VC.", revoke=3)
        elif action == "pause":
            with contextlib.suppress(Exception):
                await call.pause(chat_id)
            await self._status(event, "⏸ <b>Paused</b>", revoke=3)
        elif action == "resume":
            with contextlib.suppress(Exception):
                await call.resume(chat_id)
            await self._status(event, "▶️ <b>Resumed</b>", revoke=3)
        elif action == "replay":
            await self._play_item(None, chat_id, q[0])
            await self._status(event, "↻ <b>Replaying</b>", revoke=3)

    async def _handle_volume(self, event, query):
        if not query or not query.strip().isdigit():
            return await self._status(event, "<b>Usage:</b> <code>volume 50</code> (1–200)", revoke=3)
        vol = max(1, min(200, int(query.strip())))
        if self.current_chat is None:
            return await self._status(event, "<code>Gak ada VC aktif.</code>", revoke=2)
        try:
            call = await self._get_call()
            await call.change_volume_call(self.current_chat, vol)
            await self._status(event, f"🔊 <b>Volume: {vol}</b>", revoke=3)
        except Exception as e:
            await self._status(event, f"Volume: <code>{e}</code>", revoke=3)

    async def _handle_joinvc(self, event, query):
        try:
            chat_id = await self.client.app.get_chat(query).id if query.startswith("@") else None
        except Exception as e:
            return await self._status(event, f"Chat gak ketemu: <code>{e}</code>", revoke=3)
        chat_id = chat_id or self._resolve_chat(event)
        try:
            call = await self._get_call()
            await call.play(chat_id, await self._silent_stream())
        except Exception as e:
            return await self._status(event, f"Join VC: <code>{e}</code>", revoke=3)
        self.current_chat = chat_id
        self._queue(chat_id)
        await self._status(event, "✅ <b>Assistant masuk VC</b>", revoke=3)

    async def _handle_rejoin(self, event):
        if self.current_chat is None:
            return await self._status(event, "<code>Gak ada VC aktif.</code>", revoke=2)
        try:
            call = await self._get_call()
            await call.play(self.current_chat, await self._silent_stream())
            await self._status(event, "🔄 <b>Rejoined</b>", revoke=3)
        except Exception as e:
            await self._status(event, f"Rejoin: <code>{e}</code>", revoke=3)

    async def _handle_play(self, event, action, query):
        is_video = action == "vplay"
        if not query:
            return await self._status(event, f"<b>Usage:</b> <code>{action} &lt;judul lagu&gt;</code>")

        chat_override = None
        if not ("group" in str(getattr(event.chat, "type", "")).lower()
                or "supergroup" in str(getattr(event.chat, "type", "")).lower()):
            if query.startswith("@"):
                parts = query.split(None, 1)
                chat_override = parts[0]
                query = parts[1] if len(parts) > 1 else ""
            if not query:
                return await self._status(event, f"<code>{action} @grup &lt;judul&gt;</code>", revoke=2)

        await self._status(event, f"🔍🎶 sєᴧʀᴄʜɪηɢ ғσʀ: {query[:40]} ... ⚡✨", revoke=2)

        vid = title = author = None
        _rep = getattr(event, "reply_to_message", None)
        _rep_media = _rep and (_rep.audio or _rep.video or _rep.document or _rep.voice)
        if _rep_media:
            vid = f"tg:{_rep.chat.id}:{_rep.id}"
            _fname = None
            for _attr in (_rep.audio, _rep.video, _rep.document, _rep.voice):
                if _attr and getattr(_attr, "file_name", None):
                    _fname = _attr.file_name
                    break
            title = (_fname or "File Telegram").rsplit(".", 1)[0]
            author = "Telegram · file"
        else:
            try:
                result = await asyncio.to_thread(_yt_search_cached, query)
            except Exception as e:
                return await self._status(event, f"Search gagal: <code>{e}</code>", revoke=3)
            if not result:
                return await self._status(event, "<code>Lagu tidak ditemukan.</code>", revoke=3)
            vid, title, author = result

        try:
            if chat_override:
                c = await self.client.app.get_chat(chat_override)
                chat_id = c.id
            else:
                chat_id = self._resolve_chat(event)
        except RuntimeError as e:
            return await self._status(event, f"<code>{e}</code>", revoke=3)
        except Exception as e:
            return await self._status(event, f"{e.__class__.__name__}: <code>{e}</code>", revoke=3)

        info = {"vid": vid, "title": title, "author": author, "is_video": is_video,
                "url": f"https://www.youtube.com/watch?v={vid}" if not vid.startswith(("tg:", "plat:")) else "",
                "dur": "-", "dest": None}

        q = self._queue(chat_id)
        if q and self.current_chat == chat_id:
            q.append(info)
            pos = len(q)
            rich_ok = False
            try:
                import richpyro as rp
                from pyrogram.enums import ButtonStyle as _BS

                qrows = [
                    [rp.table_cell([ce("emo_klip", "🎵"), " Title"], align="left"),
                     rp.table_cell(title, align="left")],
                    [rp.table_cell([ce("emo_uptime", "⏱"), " Posisi"], align="left"),
                     rp.table_cell(f"#{pos}", align="left")],
                    [rp.table_cell([ce("emo_profil", "👤"), " Channel"], align="left"),
                     rp.table_cell(author or "-", align="left")],
                ]
                qblocks = [
                    rp.heading([ce("emo_net", "➕"), " ", rp.bold("Masuk Antrian")], size=2),
                    rp.table(qrows, bordered=True, striped=True, compact=False),
                    rp.buttons(
                        rp.btn("▶️", callback_data=f"music:playnow:{pos-1}".encode(), style=_BS.SUCCESS),
                        rp.btn([ce("emo_tutup", "❌")], callback_data=b"music:qclose", style=_BS.DANGER),
                    ),
                ]
                rich_ok = await self.send_rich_blocks(
                    event, qblocks, query_prefix="music", chat_id=chat_id
                )
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"queue card failed: {e!r}")
            if rich_ok:
                with contextlib.suppress(Exception):
                    await event.delete()
                return
            with contextlib.suppress(Exception):
                await self.client.app.send_message(
                    event.chat.id,
                    f"<b>➕ Masuk Antrian</b>\n<blockquote><b>{title}</b>\nPosisi: #{pos}  •  {author}</blockquote>")
            with contextlib.suppress(Exception):
                await event.delete()
            return

        q.insert(0, info)
        await self._play_item(event, chat_id, info)

    # ── callback tombol kartu ──────────────────────────────────

    @handler(_music_cb_filter, 1)
    async def on_inline_callback(self, event) -> None:
        from pyrogram.types import CallbackQuery

        if not isinstance(event, CallbackQuery):
            return
        data = event.data if isinstance(event.data, str) else (event.data or b"").decode()
        action = data.split(":", 1)[1]
        chat_id = self.current_chat

        if action == "qclose":
            with contextlib.suppress(Exception):
                await event.answer()
            with contextlib.suppress(Exception):
                msg = getattr(event, "message", None)
                if msg:
                    await msg.delete()
            return

        if action.startswith("playnow:"):
            idx = int(action.split(":", 1)[1])
            q = self._queue(chat_id) if chat_id is not None else None
            if not q or idx >= len(q):
                with contextlib.suppress(Exception):
                    await event.answer("Lagu gak ada di queue.", show_alert=True)
                return
            with contextlib.suppress(Exception):
                await event.answer("▶️ Playing now...")
            item = q.pop(idx)
            q.insert(0, item)
            await self._play_item(None, chat_id, item)
            return

        if chat_id is None:
            with contextlib.suppress(Exception):
                await event.answer("Gak ada lagu yang diputar.", show_alert=True)
            return

        if action == "close":
            with contextlib.suppress(Exception):
                await event.answer()
            with contextlib.suppress(Exception):
                msg = getattr(event, "message", None)
                if msg:
                    await msg.delete()
                else:
                    from pyrogram.utils import unpack_inline_message_id
                    ids = unpack_inline_message_id(event.inline_message_id).id
                    await self.client.app.delete_messages(self.current_chat, ids)
            return

        if action in ("skip", "stop", "pause", "resume", "replay"):
            if action in ("skip", "stop"):
                with contextlib.suppress(Exception):
                    await event.answer("⏭ Skip..." if action == "skip" else "⏹ Stop...")
                await self._handle_control(None, action)
                return
            try:
                call = await self._get_call()
                if action == "pause":
                    await call.pause(chat_id)
                    await event.answer("⏸ Paused")
                elif action == "resume":
                    await call.resume(chat_id)
                    await event.answer("▶️ Resumed")
                else:  # replay
                    q = self._queue(chat_id)
                    if q:
                        await self._play_item(None, chat_id, q[0])
                        await event.answer("↻ Replaying")
            except Exception as e:
                with contextlib.suppress(Exception):
                    await event.answer(f"❌ {e}", show_alert=True)
