from selfbot.methods.format import ce
import asyncio
import contextlib
import os
import re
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
    return bool(re.match(r"^music:(stop|skip|loop|playnow:\d+)$", data))


MUSIC_PATTERN = re.compile(
    r"^(?:play|vplay|stop|skip|loop|stream|radio)(?:\s+([\s\S]+))?$",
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
    name = "Music Assistant"
    cmds = "play|vplay <judul> | play <link spotify/sc> | reply file + play | stream <url> | skip | stop | loop"
    desc = {
        "play <judul>": "Assistant join VC & putar AUDIO dari YouTube.",
        "vplay <judul>": "Assistant join VC & putar VIDEO dari YouTube.",
        "skip": "Lewati lagu, putar berikutnya di queue.",
        "loop <1-10>": "Ulangi lagu sekarang (default 5x).",
        "stop": "Stop lagu & assistant keluar VC.",
        "e.g.": "play melukis senja",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.call = None          # PyTgCalls instance (milik assistant)
        self.current_chat = None  # chat_id VC aktif
        self.play_token = 0       # naik setiap play baru (batal watcher lama)
        self.queue = []           # antrian: list f_info dict
        self.loop_count = 0       # loop lagu saat ini (1-10, 0 = off)

    async def _wait_finish(self, chat_id: int, dest: str, token: int) -> None:
        """Tunggu durasi media habis (ffprobe) lalu assistant keluar VC."""
        dur = None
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
            with contextlib.suppress(Exception):
                import shutil
                shutil.rmtree(os.path.dirname(dest), ignore_errors=True)
            return
      
        if self.loop_count > 0 and self.queue and self.current_chat == chat_id:
            self.loop_count -= 1
            with contextlib.suppress(Exception):
                await self._play_file(None, self.queue[0])
            return
        # Hapus lagu ini dari queue head
        with contextlib.suppress(Exception):
            if self.queue and self.queue[0].get("vid") and self.queue:
                self.queue.pop(0)
        # Masih ada antrian → auto-next, jangan keluar VC
        if self.queue and self.current_chat == chat_id:
            nxt = self.queue[0]
            with contextlib.suppress(Exception):
                await self._play_file(None, nxt)
            return
        # Assistant keluar VC
        if self.current_chat == chat_id:
            call = self.call
            with contextlib.suppress(Exception):
                await call.leave_call(chat_id)
            self.current_chat = None
        with contextlib.suppress(Exception):
            import shutil
            shutil.rmtree(os.path.dirname(dest), ignore_errors=True)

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
            edited = await event.edit_message_text(text)
            if revoke and edited:
                await asyncio.sleep(revoke)
                with contextlib.suppress(Exception):
                    await edited.delete()
            return edited
        with contextlib.suppress(Exception):
            cid = getattr(getattr(event, "message", None), "chat", None) or getattr(event, "chat", None)
            if cid:
                sent = await self.client.app.send_message(cid.id, text)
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

    # ------------------------------------------------------
    # Handler
    # ------------------------------------------------------

    @handler(filters.regex(MUSIC_PATTERN), 1)
    async def on_message_out(self, event: Message) -> None:
        m = MUSIC_PATTERN.match(str(event.content).strip())
        if not m:
            return

        action = str(event.content).strip().split()[0].lower()
        query = (m.group(1) or "").strip()

        if action == "stop":
            await self._do_stop(event)
            return

        # kontrol VC simpel
        if action == "skip":
            await self._do_skip(event)
            return
        if action == "loop":
            if self.current_chat is None:
                await self._status(event, "<code>Gak ada lagu yang diputar.</code>", revoke=2)
                return
            n = 5
            if query and query.strip().isdigit():
                n = max(1, min(int(query.strip()), 10))
            self.loop_count = n
            return

        # .stream / .radio: live stream langsung ke VC (m3u8/http URL), tanpa download
        if action in ("stream", "radio"):
            if not query or not query.startswith("http"):
                return await self._status(event, "<b>Usage:</b> <code>.stream &lt;url radio/m3u8/stream&gt;</code>", revoke=2)
            try:
                chat_id = self._resolve_chat(event)
            except RuntimeError as e:
                return await self._status(event, f"<code>{e}</code>", revoke=2)
            try:
                from pytgcalls.types import MediaStream
                call = await self._get_call()
                stream = MediaStream(query, audio_flags=MediaStream.Flags.REQUIRED, video_flags=MediaStream.Flags.IGNORE)
                await call.play(chat_id, stream)
                self.current_chat = chat_id
                self.play_token += 1
                asyncio.ensure_future(self._wait_finish(chat_id, query, self.play_token))
            except Exception as e:
                return await self._status(event, f"Stream: <code>{e.__class__.__name__}: {e}</code>", revoke=2)
            with contextlib.suppress(Exception):
                await event.delete()
            await self.client.app.send_message(
                chat_id, "<b>📡 Live Stream</b>\n<blockquote>Streaming dimulai dari URL yang lu kasih</blockquote>",
                disable_web_page_preview=True,
            )
            return
        # play / vplay
        is_video = action == "vplay"
        if not query:
            await self._status(
                event, f"<b>Usage:</b> <code>{action} &lt;judul lagu&gt;</code>"
            )
            return

        # DM: first token bisa @grup
        chat_override = None
        if not self._is_group(event.chat):
            if query.startswith("@"):
                parts = query.split(None, 1)
                chat_override = parts[0]
                query = parts[1] if len(parts) > 1 else ""
            if not query:
                await self._status(event, f"<code>{action} @grup &lt;judul&gt;</code>", revoke=2)
                return

        await self._status(event, "<emoji id='5231012545799666522'>⏳</emoji>", revoke=2)

        # 0. Link platform non-YouTube (Spotify/SoundCloud/JioSaavn) via Arc
        vid = title = author = None
        _rep = getattr(event, "reply_to_message", None)
        _rep_media = _rep and (_rep.audio or _rep.video or _rep.document or _rep.voice)
        if _rep_media:
            # play file yang di-reply langsung dari Telegram (port ArcMusic telegram platform)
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
                await self._status(event, f"Arc resolve gagal: <code>{e}</code>", revoke=2)
                return
            if "spotify" in query:
                vid = f"plat:spotify:{query}"
            elif "soundcloud" in query:
                vid = f"plat:soundcloud:{query}"
            else:
                vid = f"plat:jiosaavn:{query}"
            title, author = name, "Arc · " + ("Spotify" if "spotify" in query else "SoundCloud" if "soundcloud" in query else "JioSaavn")
        else:
            # 1. Search (dengan cache TTL 6 jam)
            try:
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(None, _yt_search_cached, query)
            except Exception as e:
                await self._status(event, f"Search gagal: <code>{e}</code>", revoke=2)
                return
            if not result:
                await self._status(event, "<code>Lagu tidak ditemukan.</code>", revoke=2)
                return
            vid, title, author = result

        # 2. Resolve chat
        try:
            if chat_override:
                c = await self.client.app.get_chat(chat_override)
                chat_id = c.id
            else:
                chat_id = self._resolve_chat(event)
        except RuntimeError as e:
            await self._status(event, f"<code>{e}</code>", revoke=2)
            return
        except Exception as e:
            await self._status(event, f"{e.__class__.__name__}: <code>{e}</code>", revoke=2)
            return

        # 3. Download
        # Kalau VC lagi jalan di chat ini → masuk antrian, bukan main langsung
        if self.current_chat == chat_id and self.queue:
            plat = _plat_split(vid)
            url = plat[1] if plat else f"https://www.youtube.com/watch?v={vid}"
            req_by = getattr(getattr(event, "from_user", None), "first_name", None) or "Assistant"
            self.queue.append({"vid": vid, "title": title, "author": author,
                               "is_video": is_video, "url": url,
                               "dur": "-", "req_by": req_by})
            pos = len(self.queue)
            rich_ok = False
            try:
                import richpyro as rp
                from pyrogram.enums import ButtonStyle as _BS
                trows = [
                    [rp.table_cell([ce("emo_klip", "🎵"), " Title"], align="left"),
                     rp.table_cell(title, align="left")],
                    [rp.table_cell([ce("emo_profil", "👤"), " Channel"], align="left"),
                     rp.table_cell(author, align="left")],
                    [rp.table_cell([ce("emo_speed", "📍"), " Posisi"], align="left"),
                     rp.table_cell(f"#{pos}", align="left")],
                ]
                blocks = [
                    rp.heading([ce("emo_klip", "🎵"), " ", rp.bold("Masuk Antrian")], size=1),
                    rp.table(trows, bordered=True, striped=True),
                    rp.buttons(
                        rp.btn("Play Now", callback_data=f"music:playnow:{pos-1}".encode(), style=_BS.SUCCESS),
                        rp.btn([ce("emo_tutup", "❌")], callback_data=b"0", style=_BS.DANGER),
                    ),
                ]
                rich_ok = await self.send_rich_blocks(event, blocks, query_prefix="antrian")
                self.logger.warning(f"antrian rich: ok={rich_ok}")
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"antrian rich failed: {e!r}")
            if not rich_ok:
                cap = (
                    "<b>➕ Masuk Antrian</b>\n"
                    f"<blockquote><b>{title}</b>\n"
                    f"Posisi: #{pos}  •  {author}</blockquote>"
                )
                await self.client.app.send_message(
                    event.chat.id, cap, disable_web_page_preview=True,
                )
            with contextlib.suppress(Exception):
                await event.delete()
            return

        tmp_dir = tempfile.mkdtemp(prefix="music_")
        ext = "mp4" if is_video else "m4a"
        dest = os.path.join(tmp_dir, f"{vid}.{ext}")
        try:
            loop = asyncio.get_event_loop()
            await _download_media(vid, dest, is_video, self.client.app)
        except Exception as e:
            await self._status(event, f"Download gagal: <code>{e}</code>", revoke=2)
            return

        if not os.path.exists(dest) or os.path.getsize(dest) < 10000:
            await self._status(event, "<code>Media kosong / terlalu kecil.</code>", revoke=2)
            return

        # 3b. Mode audio: extract track audio dari MP4 → file murni audio
        if not is_video:
            audio_dest = os.path.join(tmp_dir, f"{vid}.m4a")
            try:
                proc = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-y", "-i", dest, "-vn", "-acodec", "copy", audio_dest,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
                if os.path.exists(audio_dest) and os.path.getsize(audio_dest) > 10000:
                    dest = audio_dest
            except Exception:
                pass  # pakai MP4 saja kalau ffmpeg gagal

        # 4. Assistant join & play
        try:
            call = await self._get_call()
            from pytgcalls.types import MediaStream

            if is_video:
                # Video + audio REQUIRED (jangan sampai video-only)
                # SD 480p + encoder ultrafast: kurangi beban CPU 2-core &
                # stutter/lag di VC (720p30 bikin patah-patah di server ini)
                from pytgcalls.types.stream import video_quality as _vq
                stream = MediaStream(
                    dest,
                    audio_flags=MediaStream.Flags.REQUIRED,
                    video_flags=MediaStream.Flags.REQUIRED,
                    video_parameters=_vq.VideoQuality.SD_480p,
                    ffmpeg_parameters="-preset ultrafast -tune zerolatency",
                )
            else:
                # Audio mode: file m4a murni audio → IGNORE video (kalau tidak, VC menampilkan video)
                stream = MediaStream(
                    dest,
                    audio_flags=MediaStream.Flags.REQUIRED,
                    video_flags=MediaStream.Flags.IGNORE,
                )
            await call.play(chat_id, stream)
            self.current_chat = chat_id
            self.play_token += 1
            asyncio.ensure_future(self._wait_finish(chat_id, dest, self.play_token))
        except Exception as e:
            await self._status(
                event, f"PyTgCalls: <code>{e.__class__.__name__}: {e}</code>"
            )
            return

        yt_link = f"https://www.youtube.com/watch?v={vid}"

        # Durasi via ffprobe
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "csv=p=0", dest,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await proc.communicate()
        dur_s = int(float(out.decode().strip() or 0))
        dur_txt = f"{dur_s // 60}:{dur_s % 60:02d}" if dur_s else "-"

        # Daftarkan sebagai "now playing" (queue[0])
        req_by = getattr(getattr(event, "from_user", None), "first_name", None) or "Assistant"
        self.queue.insert(0, {"vid": vid, "title": title, "author": author,
                              "is_video": is_video, "url": yt_link, "dur": dur_txt,
                              "req_by": req_by})

        # Kartu "Now Playing" — RICH: thumbnail + table + tombol (gaya animepic)
        rich_done = False
        if isinstance(event, Message):
            try:
                import richpyro as rp
                from pyrogram.enums import ButtonStyle as _BS

                trows = [
                    [rp.table_cell([ce("emo_klip", "🎵"), " Title"], align="left"),
                     rp.table_cell(title, align="left")],
                    [rp.table_cell([ce("emo_uptime", "⏱"), " Duration"], align="left"),
                     rp.table_cell(dur_txt, align="left")],
                    [rp.table_cell([ce("emo_profil", "👤"), " Channel"], align="left"),
                     rp.table_cell(author, align="left")],
                    [rp.table_cell([ce("emo_mode", "⚙️"), " Mode"], align="left"),
                     rp.table_cell("Video" if is_video else "Audio", align="left")],
                ]
                blocks = [
                    rp.heading([ce("emo_now", "🎙"), " ", rp.bold("Now Playing")], size=1),
                    rp.table(trows, bordered=True, striped=True, compact=False),
                ]
                blocks.append(rp.buttons(
                    rp.btn([ce("emo_stop", "⛔️")], callback_data=b"music:stop", style=_BS.DANGER),
                    rp.btn([ce("emo_direct", "➡️")], callback_data=b"music:skip", style=_BS.PRIMARY),
                    rp.btn([ce("emo_uptime", "⌛")], callback_data=b"music:loop", style=_BS.DEFAULT),
                    rp.btn([ce("emo_tutup", "❌")], callback_data=b"0", style=_BS.DANGER),
                ))
                rich_done = await self.send_rich_blocks(event, blocks, query_prefix="music")
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"music rich failed: {e!r}")

            if not rich_done:
                # Fallback: thumbnail + caption biasa
                try:
                    from pyrogram.types import InlineKeyboardButton as _IKB, InlineKeyboardMarkup as _IKM
                    cap = (
                        "<b>♪ Sekarang Diputar</b>\n"
                        f"<blockquote><b>{title}</b>\n"
                        f"⏱ {dur_txt}  •  {author}\n"
                        f"🎧 {'Video' if is_video else 'Audio'}</blockquote>"
                    )
                    kb = _IKM([
                        [
                            _IKB("⏹ Stop", callback_data=b"music:stop"),
                            _IKB("⏭ Skip", callback_data=b"music:skip"),
                            _IKB("🔁 Loop", callback_data=b"music:loop"),
                        ],
                        [_IKB("✕ Tutup", callback_data=b"0")],
                    ])
                    # kirim sebagai BOT — akun user gak bisa bawa tombol di
                    # pesan biasa (markup dibuang server)
                    snd = self.client.bot
                    _thumb = None if (_plat_split(vid) or vid.startswith("tg:")) else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                    if _thumb:
                        await snd.send_photo(event.chat.id, _thumb, caption=cap, reply_markup=kb)
                    else:
                        await snd.send_message(event.chat.id, cap, reply_markup=kb)
                    rich_done = True
                except Exception as e:
                    with contextlib.suppress(Exception):
                        self.logger.warning(f"music card failed: {e!r}")

        if rich_done:
            with contextlib.suppress(Exception):
                await event.delete()

    @handler(_music_cb_filter, 1)
    async def on_inline_callback(self, event) -> None:
        """Callback tombol rich dari kartu Now Playing."""
        from pyrogram.types import CallbackQuery

        if not isinstance(event, CallbackQuery):
            return
        with contextlib.suppress(Exception):
            self.logger.info(
                f"cb-music: client={'bot' if event._client is self.client.bot else 'app'} "
                f"user={getattr(getattr(event, 'from_user', None), 'id', None)} "
                f"data={event.data!r}"
            )
        user = getattr(event, "from_user", None)
        action = (event.data if isinstance(event.data, str) else event.data.decode()).split(":", 1)[1]
        # tombol kontrol VC (stop/skip/loop) owner-only; sisanya bebas
        if action in ("stop", "skip", "loop"):
            if user and user.id != self.client.app.me.id:
                with contextlib.suppress(Exception):
                    await event.answer("Gua buntungin tangan lu memek", show_alert=True)
                return
        if action == "stop":
            await self._do_stop(event)
        elif action == "skip":
            await self._do_skip(event)
        elif action == "loop":
            if self.current_chat is None:
                with contextlib.suppress(Exception):
                    await event.answer("Gak ada lagu.", show_alert=True)
                return
            self.loop_count = self.loop_count + 5 if self.loop_count < 10 else 0
            n = self.loop_count
            with contextlib.suppress(Exception):
                await event.answer(f"Loop {'OFF' if n == 0 else str(n) + 'x'}")
        elif action.startswith("playnow:"):
            idx = int(action.split(":", 1)[1])
            if not (0 <= idx < len(self.queue)):
                with contextlib.suppress(Exception):
                    await event.answer("Lagu gak ada di antrian.", show_alert=True)
                return
            # Naikin ke posisi 1 (setelah lagu yang sedang jalan), lalu skip
            item = self.queue.pop(idx)
            self.queue.insert(1, item)
            with contextlib.suppress(Exception):
                await event.answer("▶ Memutar sekarang...")
            # event=None → kartu & status dikirim ke chat VC (callback query gak bisa dipakai lama)
            await self._do_skip(None)

    async def _delete_now_playing(self) -> None:
        """Hapus kartu Now Playing yang nyangkut di chat VC."""
        msg = getattr(self, "np_msg", None)
        if msg and self.current_chat:
            with contextlib.suppress(Exception):
                await self.client.app.delete_messages(
                    self.current_chat, [msg.id], revoke=True
                )
            self.np_msg = None

    async def _do_stop(self, event) -> None:
        try:
            if self.current_chat:
                self.play_token += 1
                call = await self._get_call()
                with contextlib.suppress(Exception):
                    await call.leave_call(self.current_chat)
                self.current_chat = None
            self.loop_count = 0
            self.queue.clear()
            # hapus kartu Now Playing yang nyangkut
            with contextlib.suppress(Exception):
                await self._delete_now_playing()
        except Exception as e:
            await self._status(event, f"<code>{e}</code>", revoke=2)

    # ------------------------------------------------------
    # Queue & kontrol
    # ------------------------------------------------------

    async def _do_skip(self, event) -> None:
        if not self.queue:
            return await self._status(event, "<code>Queue kosong.</code>", revoke=2)
        self.queue.pop(0)
        # Batalin watcher lagu lama SEKARANG (token naik), biar gak nge-pop queue dobel
        self.play_token += 1
        if not self.queue:
            await self._do_stop(event)
            return
        nxt = self.queue[0]
        await self._play_file(event, nxt)

    async def _play_file(self, event, info: dict) -> None:
        """Download + play sebuah item queue (dict dengan vid/title/author/is_video)."""
        vid = info["vid"]
        is_video = info.get("is_video", False)
        tmp_dir = tempfile.mkdtemp(prefix="music_")
        ext = "mp4" if is_video else "m4a"
        dest = os.path.join(tmp_dir, f"{vid}.{ext}")
        with contextlib.suppress(Exception):
            await self._status(event, "<emoji id='5231012545799666522'>⏳</emoji>", revoke=2)
        try:
            # yt-dlp via executor (sync)
            asyncio.get_event_loop()
            await _download_media(vid, dest, is_video, self.client.app)
        except Exception as e2:
            self.logger.warning(f"music download gagal ({info.get('title')}): {e2!r}")
            await self._status(event, f"Download gagal: <code>{e2}</code>", revoke=2)
            # Antrean jangan mati: lanjut ke lagu berikutnya
            with contextlib.suppress(Exception):
                if self.queue and self.current_chat:
                    self.queue.pop(0)
                if self.queue and self.current_chat:
                    await self._play_file(None, self.queue[0])
                elif self.current_chat:
                    with contextlib.suppress(Exception):
                        await self.call.leave_call(self.current_chat)
                    self.current_chat = None
            return
        if not is_video:
            audio_dest = os.path.join(tmp_dir, f"{vid}.m4a")
            with contextlib.suppress(Exception):
                proc = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-y", "-i", dest, "-vn", "-acodec", "copy", audio_dest,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                await proc.wait()
                if os.path.exists(audio_dest) and os.path.getsize(audio_dest) > 10000:
                    dest = audio_dest
        try:
            from pytgcalls.types import MediaStream
            call = await self._get_call()
            stream = MediaStream(
                dest,
                audio_flags=MediaStream.Flags.REQUIRED,
                video_flags=MediaStream.Flags.REQUIRED if is_video else MediaStream.Flags.IGNORE,
            )
            await call.play(self.current_chat, stream)
            self.play_token += 1
            asyncio.ensure_future(self._wait_finish(self.current_chat, dest, self.play_token))
        except Exception as e:
            self.logger.warning(f"music pytgcalls gagal ({info.get('title')}): {e!r}")
            await self._status(event, f"PyTgCalls: <code>{e}</code>", revoke=2)
            # Antrean jangan mati: lanjut ke lagu berikutnya
            with contextlib.suppress(Exception):
                if self.queue:
                    self.queue.pop(0)
                if self.queue and self.current_chat:
                    await self._play_file(None, self.queue[0])
                elif self.current_chat:
                    with contextlib.suppress(Exception):
                        await self.call.leave_call(self.current_chat)
                    self.current_chat = None
            return

        # Update durasi hasil ffprobe
        dur_txt = info.get("dur", "-")
        try:
            proc = await asyncio.create_subprocess_exec(
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "csv=p=0", dest,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await proc.communicate()
            dur_s = int(float(out.decode().strip() or 0))
            if dur_s:
                dur_txt = f"{dur_s // 60}:{dur_s % 60:02d}"
                info["dur"] = dur_txt
        except Exception:
            pass
        if self.queue and self.queue[0].get("vid") == vid:
            self.queue[0] = info

        # Kartu "Now Playing" — RICH photo_block + table (auto-next via event=None)
        rich_done = False
        try:
            import richpyro as rp

            from pyrogram.enums import ButtonStyle as _BS
            trows = [
                [rp.table_cell([ce("emo_klip", "🎵"), " Title"], align="left"),
                 rp.table_cell(info["title"], align="left")],
                [rp.table_cell([ce("emo_uptime", "⏱"), " Duration"], align="left"),
                 rp.table_cell(dur_txt, align="left")],
                [rp.table_cell([ce("emo_profil", "👤"), " Channel"], align="left"),
                 rp.table_cell(info.get("author", "-"), align="left")],
                [rp.table_cell([ce("emo_mode", "⚙️"), " Mode"], align="left"),
                 rp.table_cell("Video" if is_video else "Audio", align="left")],
                [rp.table_cell([ce("emo_klip", "📚"), " Queue"], align="left"),
                 rp.table_cell(str(len(self.queue)), align="left")],
            ]
            blocks = [
                rp.table([
                    [rp.table_cell([ce("emo_speed", "🎶"), rp.bold("Now Playing")], is_header=True,
                                   colspan=2, align="center")],
                ], bordered=False, compact=False),
                rp.table(trows, bordered=True, striped=True, compact=False),
            ]
            blocks.append(rp.buttons(
                rp.btn([ce("emo_stop", "⛔️")], callback_data=b"music:stop", style=_BS.DANGER),
                rp.btn([ce("emo_direct", "➡️")], callback_data=b"music:skip", style=_BS.PRIMARY),
                rp.btn([ce("emo_tutup", "❌")], callback_data=b"0", style=_BS.DANGER),
            ))
            rich_done = await self.send_rich_blocks(
                event, blocks, query_prefix="music", chat_id=self.current_chat
            )
            if rich_done and event is not None:
                with contextlib.suppress(Exception):
                    await event.delete()
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"music rich failed: {e!r}")
        if not rich_done:
            # Fallback: thumbnail + caption biasa
            try:
                from pyrogram.types import InlineKeyboardButton as _IKB, InlineKeyboardMarkup as _IKM
                cap = (
                    "<b>♪ Sekarang Diputar</b>\n"
                    f"<blockquote><b>{info['title']}</b>\n"
                    f"⏱ {dur_txt}  •  {info.get('author', '-')}\n"
                    f"🎧 {'Video' if is_video else 'Audio'}</blockquote>"
                )
                kb = _IKM([
                    [
                        _IKB("⏹ Stop", callback_data=b"music:stop"),
                        _IKB("⏭ Skip", callback_data=b"music:skip"),
                        _IKB("🔁 Loop", callback_data=b"music:loop"),
                    ],
                    [_IKB("✕ Tutup", callback_data=b"0")],
                ])
                target_chat = self.current_chat if event is None else event.chat.id
                snd = self.client.bot
                self.logger.info(f"NP fallback: chat={target_chat} vid={vid}")
                _thumb = None if (_plat_split(vid) or vid.startswith("tg:")) else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                if _thumb:
                    sent_np = await snd.send_photo(
                        target_chat, _thumb, caption=cap, reply_markup=kb,
                    )
                else:
                    sent_np = await snd.send_message(
                        target_chat, cap, reply_markup=kb,
                    )
                self.logger.info(f"NP sent: {type(sent_np).__name__}")
                if event is not None:
                    with contextlib.suppress(Exception):
                        await event.delete()
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"music card failed: {e!r}")
