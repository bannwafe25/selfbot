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
    r"^(?:play|vplay|stop|skip|loop)(?:\s+([\s\S]+))?$",
    re.IGNORECASE,
)

YT_SEARCH_URL = "https://www.youtube.com/results"


def _clean(s: str) -> str:
    """Bersihkan sisa JSON escape dari hasil scraping YouTube."""
    s = s.encode().decode("unicode_escape", "ignore")
    for junk in ('","navigationEndpoint', '{"', '\\u0026'):
        if junk in s:
            s = s.split(junk)[0]
    return s.strip()


def _yt_search(query: str) -> tuple[str, str, str] | None:
    """Cari video di YouTube via py-yt (library), fallback scrape HTML."""
    try:
        from py_yt import VideosSearch

        results = VideosSearch(query, limit=1).result()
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
        else "bestaudio/best"
    )
    cookie_file = os.path.expanduser("~/apps/selfbot/cookies.txt")
    cookie_args = ["--cookies", cookie_file] if os.path.exists(cookie_file) else ["--no-cookies"]
    cmd = [
        ytdlp, *cookie_args, "-f", fmt, "--no-playlist", "--geo-bypass",
        "--no-warnings", "--quiet", "-o", dest,
        f"https://www.youtube.com/watch?v={video_id}",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
    if not os.path.exists(dest) or os.path.getsize(dest) < 10000:
        raise RuntimeError(f"yt-dlp gagal: {(r.stderr or r.stdout or 'kosong')[-150:]}")


def _musicapi_download_sync(video_id: str, dest: str, video: bool) -> None:
    """Download via MusicAPI milik sendiri (zpkece.cloud).

    Audio = m4a langsung (tanpa re-encode), video = mp4 720p.
    Key dari env MUSICAPI_KEY. Cadangan: yt-dlp.
    """
    import json as _json
    import urllib.request

    api_url = "https://zpkece.cloud"
    api_key = os.environ.get("MUSICAPI_KEY", "").strip() or "ZPMUSICAPIF97412E22591"
    headers = {"X-API-Key": api_key, "Content-Type": "application/json"}
    body = _json.dumps({
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "type": "video" if video else "audio",
    }).encode()
    req = urllib.request.Request(
        f"{api_url}/download", data=body, headers=headers
    )
    with urllib.request.urlopen(req, timeout=900) as r:
        data = _json.loads(r.read())
    if data.get("status") != "success":
        raise RuntimeError(f"musicapi: {data.get('detail', 'gagal')}")
    file_url = data.get("video_url" if video else "audio_url")
    if not file_url:
        raise RuntimeError("musicapi: url kosong")
    req = urllib.request.Request(file_url)
    with urllib.request.urlopen(req, timeout=600) as r:
        raw = r.read()
    if len(raw) < 10000:
        raise RuntimeError(f"musicapi: file kecil {len(raw)}B")
    with open(dest, "wb") as f:
        f.write(raw)


def _riteshyt_download_sync(video_id: str, dest: str, video: bool) -> None:
    """Download via riteshyt.in (API AloneMusic, key publik permanen).

    Cache-share: kalau lagu udah pernah didownload user lain -> langsung.
    Kalau belum -> prefetch + poll sampai ready (~25s pertama kali).
    Key env RITESHYT_API_KEY. Host valid: api.riteshyt.in (www juga hidup).
    Audio = .mp3 (fresh) atau .m4a (cache lama); video = .mp4.
    """
    import json as _json
    import time as _time
    import urllib.parse
    import urllib.request

    base = "https://api.riteshyt.in"
    api_key = os.environ.get("RITESHYT_API_KEY", "").strip() or (
        "riteshpermanent_51059fe1467bb92a2a457999"
    )
    exts = (".mp4",) if video else (".m4a", ".mp3")
    _UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/141 Safari/537.36"}

    def _try_fetch() -> None:
        for ext in exts:
            url = f"{base}/downloads/{api_key}/{video_id}{ext}"
            try:
                req = urllib.request.Request(url, headers=_UA)
                with urllib.request.urlopen(req, timeout=300) as r:
                    raw = r.read()
                if len(raw) > 10240:
                    with open(dest, "wb") as f:
                        f.write(raw)
                    return
            except Exception:
                continue
        raise RuntimeError("riteshyt: belum ada di cache")

    # 1) cache hit -> langsung balik (instant)
    try:
        _try_fetch()
        return
    except Exception:
        pass

    # 2) cache miss -> minta server download, poll sampai siap
    qs = urllib.parse.urlencode({
        "query": video_id,
        "dl_type": "video" if video else "audio",
        "prefetch": "true",
        "api_key": api_key,
    })
    req = urllib.request.Request(f"{base}/download?{qs}", headers=_UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        _json.loads(r.read())

    deadline = _time.monotonic() + (90 if video else 60)
    while _time.monotonic() < deadline:
        _time.sleep(4)
        try:
            _try_fetch()
            return
        except Exception:
            continue
    raise RuntimeError("riteshyt: timeout prefetch")


def _inflex_download_sync(video_id: str, dest: str, video: bool) -> None:
    """Download via InflexAPI (audio ogg/opus; video ivf+mux ffmpeg).

    Cepat (server mereka pre-encode + cache share). Key env INFLEX_API_KEY.
    CATATAN: key publik expired 13 Des 2026 — setelah itu fallback
    MusicAPI sendiri -> yt-dlp.
    """
    import json as _json
    import subprocess
    import urllib.request

    api_url = "http://201.18.222.133"
    api_key = os.environ.get("INFLEX_API_KEY", "").strip() or "INFLEX37954428D"
    headers = {"X-API-KEY": api_key, "Content-Type": "application/json"}
    body = _json.dumps({
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "type": "video" if video else "audio",
    }).encode()
    req = urllib.request.Request(f"{api_url}/download", data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=120) as r:
        data = _json.loads(r.read())
    if data.get("status") != "success":
        raise RuntimeError(f"inflex: {data.get('detail', 'gagal')}")

    def _fetch(url: str, out: str) -> None:
        req = urllib.request.Request(url, headers={"X-API-KEY": api_key})
        with urllib.request.urlopen(req, timeout=600) as r:
            raw = r.read()
        if len(raw) < 1024:
            raise RuntimeError("inflex: file kecil")
        with open(out, "wb") as f:
            f.write(raw)

    if not video:
        audio_url = data.get("audio_url") or data.get("stream_url")
        if not audio_url:
            raise RuntimeError("inflex: audio_url kosong")
        _fetch(audio_url, dest)
        return

    video_url = data.get("video_url") or data.get("stream_url")
    audio_url = data.get("audio_url")
    if not video_url:
        raise RuntimeError("inflex: video_url kosong")
    tmp_v = f"{dest}.v.ivf"
    tmp_a = f"{dest}.a.ogg"
    try:
        _fetch(video_url, tmp_v)
        if audio_url:
            _fetch(audio_url, tmp_a)
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", tmp_v,
                 "-i", tmp_a, "-c:v", "copy", "-c:a", "aac",
                 "-movflags", "+faststart", dest],
                capture_output=True, timeout=300,
            )
        else:
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", tmp_v,
                 "-c:a", "aac", "-movflags", "+faststart", dest],
                capture_output=True, timeout=300,
            )
        if not os.path.exists(dest) or os.path.getsize(dest) < 10000:
            raise RuntimeError("inflex: mux gagal")
    finally:
        for t in (tmp_v, tmp_a):
            if os.path.exists(t):
                os.remove(t)


def _download_media(video_id: str, dest: str, video: bool) -> None:
    """Download media (sinkron): riteshyt.in utama (cache-share gratis),
    MusicAPI sendiri kedua, InflexAPI ketiga, yt-dlp terakhir."""
    try:
        _riteshyt_download_sync(video_id, dest, video)
        return
    except Exception:
        pass
    try:
        _musicapi_download_sync(video_id, dest, video)
        return
    except Exception:
        pass
    try:
        _inflex_download_sync(video_id, dest, video)
        return
    except Exception:
        pass
    _ytdlp_download(video_id, dest, video)


class Music(Module):
    name = "Music Assistant"
    cmds = "play|vplay <judul> | skip | stop"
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

    def _thumb_path(self, vid: str) -> str | None:
        """Unduh thumbnail YouTube ke /tmp (cache), return path atau None."""
        if not vid:
            return None
        path = f"/tmp/mthumb_{vid}.jpg"
        if os.path.isfile(path) and os.path.getsize(path) > 3000:
            return path
        try:
            import urllib.request
            for name in ("mqdefault", "hqdefault"):
                try:
                    urllib.request.urlretrieve(
                        f"https://i.ytimg.com/vi/{vid}/{name}.jpg", path)
                    if os.path.getsize(path) > 3000:
                        # Resize ke 320px lebar biar thumbnail kecil
                        try:
                            from PIL import Image
                            im = Image.open(path)
                            w = 320
                            h = int(im.height * w / im.width)
                            im.resize((w, h)).convert("RGB").save(path, "JPEG", quality=85)
                        except Exception:
                            pass
                        return path
                except Exception:
                    continue
        except Exception:
            pass
        return None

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

        await self._status(event, "<b>sabar ya kntl</b>", revoke=2)

        # 1. Search
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, _yt_search, query)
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
            url = f"https://www.youtube.com/watch?v={vid}"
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
                        rp.btn("Tutup", callback_data=b"0", style=_BS.DANGER),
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
            await loop.run_in_executor(None, _download_media, vid, dest, is_video)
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
                stream = MediaStream(
                    dest,
                    audio_flags=MediaStream.Flags.REQUIRED,
                    video_flags=MediaStream.Flags.REQUIRED,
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
                    [rp.table_cell("Mode", align="left"),
                     rp.table_cell("Video" if is_video else "Audio", align="left")],
                ]
                blocks = [
                    rp.heading([ce("emo_msg", "🎶"), " ", rp.bold("Now Playing")], size=1),
                    rp.table(trows, bordered=True, striped=True, compact=False),
                ]
                blocks.append(rp.buttons(
                    rp.btn("Stop", callback_data=b"music:stop", style=_BS.DANGER),
                    rp.btn("Skip", callback_data=b"music:skip", style=_BS.PRIMARY),
                    rp.btn("Loop", callback_data=b"music:loop", style=_BS.DEFAULT),
                    rp.btn("Tutup", callback_data=b"0", style=_BS.DANGER),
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
                    await snd.send_photo(
                        event.chat.id, f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                        caption=cap, reply_markup=kb,
                    )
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
        user = getattr(event, "from_user", None)
        if user and user.id != self.client.app.me.id:
            with contextlib.suppress(Exception):
                await event.answer("Tombol ini cuma buat owner.", show_alert=True)
            return
        action = (event.data if isinstance(event.data, str) else event.data.decode()).split(":", 1)[1]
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

    def _now(self) -> dict | None:
        return self.queue[0] if self.queue else None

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
            await self._status(event, "<b>sabar ya kntl</b>", revoke=2)
        try:
            # yt-dlp via executor (sync)
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, _download_media, vid, dest, is_video)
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
                [rp.table_cell("Mode", align="left"),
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
                rp.btn("Stop", callback_data=b"music:stop", style=_BS.DANGER),
                rp.btn("Skip", callback_data=b"music:skip", style=_BS.PRIMARY),
                rp.btn("Tutup", callback_data=b"0", style=_BS.DANGER),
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
                sent_np = await snd.send_photo(
                    target_chat, f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                    caption=cap, reply_markup=kb,
                )
                self.logger.info(f"NP sent: {type(sent_np).__name__}")
                if event is not None:
                    with contextlib.suppress(Exception):
                        await event.delete()
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"music card failed: {e!r}")
