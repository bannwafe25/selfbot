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
    r"^(?:play|vplay|stop|skip|pause|resume|end|stream|radio)(?:\s+([\s\S]+))?$",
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
    """Music VC module — arsitektur mengikuti MusicSp (queue per-chat, kartu
    Now Playing dengan tombol kontrol, playlist per-user di Mongo)."""

    name = "Music Assistant"
    cmds = "play|vplay <judul> | skip | stop"
    desc = {
        "play <judul>": "Assistant join VC & putar AUDIO (YouTube/Spotify/SoundCloud).",
        "vplay <judul>": "Assistant join VC & putar VIDEO.",
        "skip": "Lewati lagu.",
        "stop": "Stop lagu & assistant keluar VC.",
        "e.g.": "play melukis senja",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.call = None            # PyTgCalls instance (milik assistant)
        self.current_chat = None    # chat_id VC aktif
        self.play_token = 0         # naik setiap play baru (batal watcher lama)
        self.queues = {}            # chat_id -> list of dict (index 0 = now playing)
        self.loop_count = {}        # chat_id -> sisa loop (0 = off)
        self.paused = set()         # chat_id yang lagi pause
        self.np_msgs = {}           # chat_id -> kartu Now Playing terakhir

    # ------------------------------------------------------
    # State queue per-chat (gaya MusicSp: db[chat_id], index 0 = playing)
    # ------------------------------------------------------

    def _queue(self, chat_id: int | None) -> list:
        if chat_id is None:
            return []
        return self.queues.setdefault(chat_id, [])

    def _loop(self, chat_id: int | None) -> int:
        return self.loop_count.get(chat_id, 0) if chat_id else 0

    @staticmethod
    def _cleanup(dest: str | None) -> None:
        """Hapus tmp dir file yang sudah selesai (aman kalau None)."""
        if not dest:
            return
        with contextlib.suppress(Exception):
            d = os.path.dirname(dest)
            if "music_" in os.path.basename(d):
                shutil.rmtree(d, ignore_errors=True)

    # ------------------------------------------------------
    # PyTgCalls milik ASSISTANT
    # ------------------------------------------------------

    async def _get_call(self):
        if getattr(self.client, "assistant", None) is None:
            raise RuntimeError("Session assistant belum tersedia.")
        if self.call is None:
            from pytgcalls import PyTgCalls

            self.call = PyTgCalls(self.client.assistant)
            await self.call.start()
        return self.call

    # ------------------------------------------------------
    # Helpers
    # ------------------------------------------------------

    async def _status(self, event: Message, text: str, revoke: int = 2):
        if event is None:
            # auto-next tanpa event → kirim ke chat VC
            if self.current_chat:
                with contextlib.suppress(Exception):
                    sent = await self.client.app.send_message(self.current_chat, text)
                    if revoke and sent:
                        await asyncio.sleep(revoke)
                        with contextlib.suppress(Exception):
                            await sent.delete()
                    return sent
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
                return sent
        return None

    def _is_group(self, chat) -> bool:
        t = str(getattr(chat, "type", "")).lower()
        return ("group" in t) or ("channel" in t) or ("supergroup" in t)

    def _resolve_chat(self, event: Message) -> int:
        if self._is_group(event.chat):
            return event.chat.id
        raise RuntimeError(
            "Command harus dari dalam grup, atau pakai: play @grup <judul>"
        )

    @staticmethod
    async def _ffprobe_dur(dest: str) -> str:
        """Durasi via ffprobe → 'm:ss' atau '-'."""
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
    def _build_stream(dest: str, video: bool):
        """MediaStream gaya MusicSp._build_stream (video=SD 480p ultrafast)."""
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

    # ------------------------------------------------------
    # Watcher selesai lagu (reuse _wait_finish lama) → auto-next / loop
    # ------------------------------------------------------

    async def _wait_finish(self, chat_id: int, token: int) -> None:
        dur = None
        q = self._queue(chat_id)
        dest = q[0].get("dest") if q else None
        if dest and os.path.exists(dest):
            with contextlib.suppress(Exception):
                proc = await asyncio.create_subprocess_exec(
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "csv=p=0", dest,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                )
                out, _ = await proc.communicate()
                dur = float(out.decode().strip())
        if dur and dur > 0:
            await asyncio.sleep(dur + 5)
        else:
            await asyncio.sleep(240)  # fallback

        # Kalau sudah ada play baru manual (token beda), watcher ini batal
        if self.play_token != token:
            return
        if self.current_chat != chat_id:
            return

        q = self._queue(chat_id)
        if not q:
            return
        # Loop: ulangi lagu sekarang, jangan pop
        loop_n = self._loop(chat_id)
        if loop_n > 0:
            self.loop_count[chat_id] = loop_n - 1
            asyncio.ensure_future(self._play_file(None, chat_id, q[0]))
            return
        # Hapus lagu selesai dari head, lanjut berikutnya
        popped = q.pop(0)
        self._cleanup(popped.get("dest"))
        if q:
            asyncio.ensure_future(self._play_file(None, chat_id, q[0]))
            return
        # Queue habis → assistant keluar VC
        self.queues.pop(chat_id, None)
        self.paused.discard(chat_id)
        with contextlib.suppress(Exception):
            call = await self._get_call()
            await call.leave_call(chat_id)
        if self.current_chat == chat_id:
            self.current_chat = None

    # ------------------------------------------------------
    # Putar satu item queue + kartu Now Playing
    # ------------------------------------------------------

    async def _play_file(self, event, chat_id: int, info: dict) -> None:
        """Download (kalau perlu) + play sebuah item queue via assistant."""
        vid = info["vid"]
        is_video = info.get("is_video", False)
        self.paused.discard(chat_id)

        dest = info.get("dest")
        if not dest or not os.path.exists(dest):
            tmp_dir = tempfile.mkdtemp(prefix="music_")
            dest = os.path.join(tmp_dir, f"{vid}.{'mp4' if is_video else 'm4a'}")
            if event is not None:
                await self._status(event, "<emoji id='5231012545799666522'>⏳</emoji>", revoke=2)
            try:
                await _download_media(vid, dest, is_video, self.client.app)
            except Exception as e:
                self.logger.warning(f"download gagal ({info.get('title')}): {e!r}")
                await self._status(event, f"Download gagal: <code>{e}</code>", revoke=2)
                # Antrean jangan mati: lanjut ke lagu berikutnya
                q = self._queue(chat_id)
                with contextlib.suppress(Exception):
                    if q and q[0] is info:
                        q.pop(0)
                    if q:
                        await self._play_file(None, chat_id, q[0])
                    else:
                        await self._leave(chat_id)
                return
            if not is_video:
                # Audio mode: extract track audio → file m4a murni
                audio_dest = os.path.join(tmp_dir, f"{vid}_a.m4a")  # beda nama dari dest!
                with contextlib.suppress(Exception):
                    proc = await asyncio.create_subprocess_exec(
                        "ffmpeg", "-y", "-i", dest, "-vn", "-acodec", "copy", audio_dest,
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                    await proc.wait()
                    if os.path.exists(audio_dest) and os.path.getsize(audio_dest) > 10000:
                        with contextlib.suppress(Exception):
                            os.remove(dest)  # hapus file asli saja, JANGAN dir (audio_dest masih di situ)
                        dest = audio_dest
            info["dest"] = dest

        try:
            call = await self._get_call()
            await call.play(chat_id, self._build_stream(dest, is_video))
            self.current_chat = chat_id
            self.play_token += 1
            asyncio.ensure_future(self._wait_finish(chat_id, self.play_token))
        except Exception as e:
            import traceback as _tb
            self.logger.warning(f"pytgcalls gagal ({info.get('title')}): {e!r}\n{_tb.format_exc()}\ndest={dest!r} exists={os.path.exists(dest)}")
            await self._status(event, f"PyTgCalls: <code>{e}</code>", revoke=2)
            q = self._queue(chat_id)
            with contextlib.suppress(Exception):
                if q and q[0] is info:
                    q.pop(0)
                if q:
                    await self._play_file(None, chat_id, q[0])
                else:
                    await self._leave(chat_id)
            return

        if not info.get("dur") or info.get("dur") == "-":
            info["dur"] = await self._ffprobe_dur(dest)
        q = self._queue(chat_id)
        if q and q[0] is info:
            q[0] = info
        await self._send_np_card(event, chat_id, info)

    async def _leave(self, chat_id: int) -> None:
        """Assistant keluar VC + reset state chat."""
        with contextlib.suppress(Exception):
            call = await self._get_call()
            await call.leave_call(chat_id)
        self.queues.pop(chat_id, None)
        self.paused.discard(chat_id)
        self.loop_count.pop(chat_id, None)
        if self.current_chat == chat_id:
            self.current_chat = None
        await self._delete_now_playing(chat_id)

    # ------------------------------------------------------
    # Kartu Now Playing (rich blocks → fallback bot photo + tombol)
    # ------------------------------------------------------

    def _np_text(self, info: dict, chat_id: int) -> str:
        q = self._queue(chat_id)
        loop_n = self._loop(chat_id)
        return (
            "<b>♪ Now Playing</b>\n"
            f"<blockquote><b>{info.get('title', '?')}</b>\n"
            f"⏱ {info.get('dur', '-')}  •  {info.get('author', '-')}\n"
            f"🎧 {'Video' if info.get('is_video') else 'Audio'}"
            + (f"  •  🔁 Loop: {loop_n}x" if loop_n else "")
            + "</blockquote>"
        )

    async def _send_np_card(self, event, chat_id: int, info: dict) -> None:
        # Hapus kartu sebelumnya biar chat gak numpuk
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

        # Fallback: thumbnail + caption biasa via BOT (userbot gak bisa bawa tombol)
        vid = info.get("vid", "")
        try:
            from pyrogram.types import InlineKeyboardButton as _IKB, InlineKeyboardMarkup as _IKM

            kb = _IKM([
                [
                    _IKB("⏭", callback_data="music:skip"),
                    _IKB("⏹", callback_data="music:stop"),
                    _IKB("✕ Tutup", callback_data="music:close"),
                ],
            ])
            snd = self.client.bot
            target = chat_id if event is None else event.chat.id
            _thumb = (
                None
                if (_plat_split(vid) or vid.startswith("tg:"))
                else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            )
            if _thumb:
                sent = await snd.send_photo(
                    target, _thumb, caption=self._np_text(info, chat_id), reply_markup=kb
                )
            else:
                sent = await snd.send_message(
                    target, self._np_text(info, chat_id), reply_markup=kb
                )
            self.np_msgs[chat_id] = sent
            if event is not None:
                with contextlib.suppress(Exception):
                    await event.delete()
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"music card failed: {e!r}")

    async def _delete_now_playing(self, chat_id: int | None = None) -> None:
        """Hapus kartu Now Playing yang nyangkut di chat VC."""
        msg = self.np_msgs.pop(chat_id, None) if chat_id else None
        if msg and chat_id:
            with contextlib.suppress(Exception):
                await self.client.app.delete_messages(chat_id, [msg.id], revoke=True)

    # ------------------------------------------------------
    # Handler command (text sudah TANPA prefix)
    # ------------------------------------------------------

    @handler(filters.regex(MUSIC_PATTERN), 1)
    async def on_message_out(self, event: Message) -> None:
        text = self.message_text(event).strip()
        m = MUSIC_PATTERN.match(text)
        if not m:
            return
        action = text.split()[0].lower()
        query = (m.group(1) or "").strip()

        # ── Kontrol playback (semua butuh VC aktif) ──
        if action in ("pause", "resume", "skip", "stop", "end"):
            return await self._handle_control(event, action, query)

        # ── play / vplay ──
        if action in ("play", "vplay"):
            return await self._handle_play(event, action, query)

    async def _handle_control(self, event: Message, action: str, query: str) -> None:
        chat_id = self.current_chat
        if action in ("play", "vplay") or chat_id is None:
            # kontrol harus tahu chat VC; stop/end boleh dari grup mana pun
            try:
                chat_id = self._resolve_chat(event)
            except RuntimeError as e:
                if action in ("stop", "end", "skip"):
                    return await self._status(event, f"<code>{e}</code>", revoke=2)
                return await self._status(event, "<code>Gak ada lagu yang diputar.</code>", revoke=2)

        if action in ("stop", "end"):
            return await self._do_stop(event, chat_id)

        q = self._queue(chat_id)
        if not q or self.current_chat != chat_id:
            return await self._status(event, "<code>Gak ada lagu yang diputar.</code>", revoke=2)


        elif action == "resume":
            if chat_id not in self.paused:
                return await self._status(event, "<code>Lagu lagi jalan, gak di-pause.</code>", revoke=2)
            try:
                call = await self._get_call()
                await call.resume(chat_id)
                self.paused.discard(chat_id)
                await self._status(event, "▶️ <b>Resumed</b>", revoke=2)
            except Exception as e:
                await self._status(event, f"Resume: <code>{e}</code>", revoke=2)

        elif action == "skip":
            await self._do_skip(event, chat_id)

        if not q:
            return await self._status(event, "<code>Queue kosong.</code>", revoke=2)
        self.play_token += 1  # batalin watcher lagu lama biar gak pop dobel
        popped = q.pop(0)
        self._cleanup(popped.get("dest"))
        if not q:
            return await self._do_stop(event, chat_id)
        await self._status(event, "⏭ <b>Skipped</b>", revoke=2)
        await self._play_file(None, chat_id, q[0])

    async def _do_stop(self, event, chat_id: int) -> None:
        try:
            self.play_token += 1
            q = self._queue(chat_id)
            for item in q:
                self._cleanup(item.get("dest"))
            if self.current_chat == chat_id or q:
                await self._leave(chat_id)
            self.queues.pop(chat_id, None)
            self.paused.discard(chat_id)
            await self._delete_now_playing(chat_id)
            await self._status(event, "⏹ <b>Stopped</b> — assistant keluar VC.", revoke=3)
        except Exception as e:
            await self._status(event, f"<code>{e}</code>", revoke=2)

    async def _do_skip(self, event, chat_id: int) -> None:
        q = self._queue(chat_id)
        if not q:
            return await self._status(event, "<code>Gak ada lagu yang diputar.</code>", revoke=2)
        self.play_token += 1  # batalin watcher lagu lama
        popped = q.pop(0)
        self._cleanup(popped.get("dest"))
        if not q:
            await self._leave(chat_id)
            await self._status(event, "⏭ <b>Skipped</b> — antrean habis, assistant keluar.", revoke=3)
        else:
            asyncio.ensure_future(self._play_file(None, chat_id, q[0]))
            await self._status(event, "⏭ <b>Skipped</b>", revoke=2)

    async def _handle_playlist(self, event: Message, query: str) -> None:
        col = self.client.db["music_playlist"]
        uid = event.sender_id
        if not query or query.lower() in ("show", "list"):
            docs = [d async for d in col.find({"user_id": uid}).sort("pos", 1).limit(15)]
            if not docs:
                return await self._status(event, "<code>Playlist kosong. Tambah: playlist add &lt;judul&gt;</code>", revoke=5)
            lines = [f"<b>{d['pos']}.</b> {d['title']} — <i>{d.get('author', '')}</i>" for d in docs]
            return await self._status(event, "💽 <b>Playlist kamu:</b>\n" + "\n".join(lines), revoke=15)

        sub = query.split(None, 1)
        verb = sub[0].lower()
        rest = sub[1].strip() if len(sub) > 1 else ""

        if verb == "add":
            if not rest:
                return await self._status(event, "<b>Usage:</b> <code>playlist add &lt;judul&gt;</code>", revoke=3)
            meta = await asyncio.to_thread(_yt_search_cached, rest)
            if not meta:
                return await self._status(event, "<code>Lagu gak ketemu.</code>", revoke=3)
            vid, title, author = meta
            last = await col.find_one({"user_id": uid}, sort=[("pos", -1)])
            pos = (last["pos"] + 1) if last else 1
            await col.insert_one({"user_id": uid, "pos": pos, "vid": vid, "title": title, "author": author})
            return await self._status(event, f"✅ Ditambahkan ke playlist: <b>{title}</b>", revoke=5)

        if verb == "del":
            n = int(rest) if rest.isdigit() else None
            if not n:
                return await self._status(event, "<b>Usage:</b> <code>playlist del &lt;nomor&gt;</code>", revoke=3)
            await col.delete_one({"user_id": uid, "pos": n})
            return await self._status(event, f"🗑️ Item #{n} dihapus.", revoke=3)

        if verb == "clear":
            await col.delete_many({"user_id": uid})
            return await self._status(event, "🧹 Playlist dikosongkan.", revoke=3)

        if verb == "play":
            # Enqueue semua isi playlist ke VC aktif
            chat_id = self.current_chat
            if chat_id is None:
                try:
                    chat_id = self._resolve_chat(event)
                except RuntimeError as e:
                    return await self._status(event, f"<code>{e}</code>", revoke=3)
            docs = [d async for d in col.find({"user_id": uid}).sort("pos", 1)]
            if not docs:
                return await self._status(event, "<code>Playlist kosong.</code>", revoke=3)
            q = self._queue(chat_id)
            empty = not q
            for d in docs:
                q.append({"vid": d["vid"], "title": d["title"], "author": d.get("author", "")})
            await self._status(event, f"💽 {len(docs)} lagu playlist masuk queue ✅", revoke=5)
            if empty:
                await self._play_file(None, chat_id, q[0])
            return

        return await self._status(event, "<b>Usage:</b> playlist [list|add|del|clear|play]", revoke=3)

    # ------------------------------------------------------
    # play / vplay (file TG, link platform, YouTube search)
    # ------------------------------------------------------

    async def _handle_play(self, event: Message, action: str, query: str) -> None:
        is_video = action == "vplay"
        if not query:
            return await self._status(event, f"<b>Usage:</b> <code>{action} &lt;judul lagu&gt;</code>")

        # DM: first token bisa @grup
        chat_override = None
        if not self._is_group(event.chat):
            if query.startswith("@"):
                parts = query.split(None, 1)
                chat_override = parts[0]
                query = parts[1] if len(parts) > 1 else ""
            if not query:
                return await self._status(event, f"<code>{action} @grup &lt;judul&gt;</code>", revoke=2)

        await self._status(event, "<emoji id='5231012545799666522'>⏳</emoji>", revoke=2)

        # 0. File TG di-reply / link platform non-YouTube / YouTube search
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
        elif PLAT_URL_RE.match(query):
            try:
                name, _cdn = await asyncio.to_thread(_arc_platform_resolve, query)
            except Exception as e:
                return await self._status(event, f"Arc resolve gagal: <code>{e}</code>", revoke=2)
            if "spotify" in query:
                vid = f"plat:spotify:{query}"
            elif "soundcloud" in query:
                vid = f"plat:soundcloud:{query}"
            else:
                vid = f"plat:jiosaavn:{query}"
            title, author = name, "Arc · " + (
                "Spotify" if "spotify" in query else "SoundCloud" if "soundcloud" in query else "JioSaavn"
            )
        else:
            try:
                result = await asyncio.to_thread(_yt_search_cached, query)
            except Exception as e:
                return await self._status(event, f"Search gagal: <code>{e}</code>", revoke=2)
            if not result:
                return await self._status(event, "<code>Lagu tidak ditemukan.</code>", revoke=2)
            vid, title, author = result

        # 1. Resolve chat tujuan
        try:
            if chat_override:
                c = await self.client.app.get_chat(chat_override)
                chat_id = c.id
            else:
                chat_id = self._resolve_chat(event)
        except RuntimeError as e:
            return await self._status(event, f"<code>{e}</code>", revoke=2)
        except Exception as e:
            return await self._status(event, f"{e.__class__.__name__}: <code>{e}</code>", revoke=2)

        req_by = getattr(getattr(event, "from_user", None), "first_name", None) or "Assistant"
        plat = _plat_split(vid)
        url = plat[1] if plat else f"https://www.youtube.com/watch?v={vid}"
        info = {"vid": vid, "title": title, "author": author, "is_video": is_video,
                "url": url, "dur": "-", "req_by": req_by, "dest": None}

        # 2. VC lagi jalan di chat ini → masuk antrian (gaya MusicSp: append ke queue)
        q = self._queue(chat_id)
        if q and self.current_chat == chat_id:
            q.append(info)
            pos = len(q)
            # Kartu rich "Masuk Antrian" (gaya MusicSp) — tombol tutup biar bisa ditutup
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
            cap = (
                "<b>➕ Masuk Antrian</b>\n"
                f"<blockquote><b>{title}</b>\n"
                f"Posisi: #{pos}  •  {author}</blockquote>"
            )
            with contextlib.suppress(Exception):
                await self.client.app.send_message(event.chat.id, cap, disable_web_page_preview=True)
            with contextlib.suppress(Exception):
                await event.delete()
            return

        # 3. Play langsung
        q.insert(0, info)
        await self._play_file(event, chat_id, info)

    # ------------------------------------------------------
    # Callback tombol kartu Now Playing
    # ------------------------------------------------------

    @handler(_music_cb_filter, 1)
    async def on_inline_callback(self, event) -> None:
        """Callback tombol dari kartu Now Playing."""
        from pyrogram.types import CallbackQuery

        if not isinstance(event, CallbackQuery):
            return
        data = event.data if isinstance(event.data, str) else (event.data or b"").decode()
        action = data.split(":", 1)[1]

        if action == "qclose":
            with contextlib.suppress(Exception):
                await event.answer()
            with contextlib.suppress(Exception):
                from pyrogram.utils import unpack_inline_message_id
                ids = unpack_inline_message_id(event.inline_message_id).id
                await self.client.app.delete_messages(self.current_chat or self.client.app.me.id, ids)
            with contextlib.suppress(Exception):
                msg = getattr(event, "message", None)
                if msg:
                    await msg.delete()
            return
        chat_id = self.current_chat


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
            with contextlib.suppress(Exception):
                call = await self._get_call()
                await self._play_file(None, chat_id, item)
            return

        # kontrol playback owner-only
        user = getattr(event, "from_user", None)
        if user and user.id != self.client.app.me.id:
            with contextlib.suppress(Exception):
                await event.answer("Bukan tombol lu 😌", show_alert=True)
            return

        if action == "close":
            done = False
            with contextlib.suppress(Exception):
                await event.answer()
            # Kartu inline: hapus via akun utama (pemilik pesan) pakai inline_message_id
            with contextlib.suppress(Exception):
                from pyrogram.utils import unpack_inline_message_id
                ids = unpack_inline_message_id(event.inline_message_id).id
                chat = self.current_chat or self.client.app.me.id
                await self.client.app.delete_messages(chat, ids)
                done = True
            if not done:
                with contextlib.suppress(Exception):
                    msg = getattr(event, "message", None)
                    if msg:
                        await msg.delete()
                        done = True
            if not done:
                with contextlib.suppress(Exception):
                    await event.edit_message_text("<i>❌ Kartu ditutup.</i>")
            return

        if chat_id is None:
            with contextlib.suppress(Exception):
                await event.answer("Gak ada lagu yang diputar.", show_alert=True)
            return

        if action == "pause":
            if chat_id in self.paused:
                with contextlib.suppress(Exception):
                    await event.answer("Udah pause.", show_alert=True)
                return
            with contextlib.suppress(Exception):
                call = await self._get_call()
                await call.pause(chat_id)
                self.paused.add(chat_id)
                await event.answer("⏸ Paused")
        elif action == "resume":
            if chat_id not in self.paused:
                with contextlib.suppress(Exception):
                    await event.answer("Lagi jalan.", show_alert=True)
                return
            with contextlib.suppress(Exception):
                call = await self._get_call()
                await call.resume(chat_id)
                self.paused.discard(chat_id)
                await event.answer("▶️ Resumed")
        elif action == "skip":
            with contextlib.suppress(Exception):
                await event.answer("⏭ Skip...")
            await self._do_skip(None, chat_id)
        elif action == "stop":
            await self._do_stop(None, chat_id)
