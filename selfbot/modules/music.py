"""Music module — putar musik di voice chat (play/vplay/skip/stop).

Flow: search → (queue card + PlayNow) | download → join VC → NP rich card.
Engine download: ytmusic lokal (zpkece API), fallback yt-dlp. Cache: downloads/{id}.m4a.
Auto-next via pytgcalls StreamEnded. Queue: current + pending per chat."""

import asyncio
import contextlib
import os
import re
import shutil

from pyrogram import filters
from pyrogram.types import CallbackQuery, Message

from selfbot.listener import handler
from selfbot.module import Module

MUSIC_PATTERN = re.compile(r"^(?:play|vplay|skip|stop|end)(?:\s+([\s\S]+))?$", re.IGNORECASE)
DURATION_LIMIT = 90  # menit
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "downloads")


async def _cb(flt, event):
    if not isinstance(event, CallbackQuery):
        return False
    data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
    return bool(re.match(r"^music:(skip|stop|close|playnow:[0-9a-f]{8})$", data))


def _ytsp_search(query):
    """YouTube search via yt-search-python (Innertube, tanpa API key) → dict track, atau None."""
    from youtubesearchpython import VideosSearch

    res = VideosSearch(query, limit=1).result().get("result") or []
    if not res:
        return None
    v = res[0]
    vid = v.get("id")
    if not vid:
        return None
    dur = str(v.get("duration") or "")
    dur_sec = 0
    m = re.match(r"(?:(\d+):)?(\d+):(\d+)", dur)
    if m:
        parts = [int(x) for x in m.groups() if x is not None]
        dur_sec = sum(p * 60**i for i, p in enumerate(reversed(parts)))
    chan = v.get("channel")
    author = (chan.get("name") if isinstance(chan, dict) else chan) or "-"
    thumbs = v.get("thumbnails") or []
    thumb = (thumbs[-1].get("url") if thumbs and isinstance(thumbs[-1], dict) else "") or \
        f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    return {
        "vidid": vid,
        "title": v.get("title") or "?",
        "author": author,
        "duration_min": dur or "-",
        "duration_sec": dur_sec,
        "thumb": thumb,
    }


def _ytm_search(query):
    """YouTube search via engine ytmusic lokal (127.0.0.1:8100 /search) → dict track, atau None."""
    import httpx

    base = os.getenv("YTM_URL", "http://127.0.0.1:8100")
    r = httpx.get(f"{base}/search", params={"q": query},
                  headers={"X-API-Key": os.getenv("YTM_API_KEY", ""), "User-Agent": "selfbot"},
                  timeout=10)
    if r.status_code != 200:
        return None
    data = r.json()

    found = []

    def _walk(node):
        if len(found) >= 1:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "musicResponsiveListItemRenderer" and isinstance(v, dict):
                    vid = (v.get("playlistItemData") or {}).get("videoId")
                    cols = v.get("flexColumns") or []
                    if not vid or len(cols) < 2:
                        continue
                    c0 = cols[0]["musicResponsiveListItemFlexColumnRenderer"]["text"]["runs"]
                    c1 = cols[1]["musicResponsiveListItemFlexColumnRenderer"]["text"]["runs"]
                    title = "".join(x.get("text", "") for x in c0).strip()
                    kind = (c1[0].get("text") if c1 else "") or ""
                    if "Song" not in kind and "Video" not in kind:
                        continue  # skip playlist/podcast/artist
                    dur = next((x.get("text", "") for x in c1 if re.match(r"^\d+:\d+$", x.get("text", ""))), "")
                    author = next((x.get("text", "").strip() for x in c1[1:]
                                   if x.get("text", "").strip() not in ("•", "") and
                                   not re.match(r"^[\d:.]+$", x.get("text", "").strip()) and
                                   "play" not in x.get("text", "").lower() and
                                   "view" not in x.get("text", "").lower()), "")
                    if not author:
                        # WEB_REMIX tanpa subtitle: nama artis ada di label tombol play
                        # ("Play Teh Hijau - Tulus")
                        lbl = (((((v.get("overlay") or {}).get("musicItemThumbnailOverlayRenderer") or {})
                                .get("content") or {}).get("musicPlayButtonRenderer") or {})
                               .get("accessibilityPlayData") or {}).get("accessibilityData", {}).get("label", "")
                        if " - " in lbl:
                            author = lbl.rsplit(" - ", 1)[-1].strip()
                    author = author or "-"
                    thumbs = (((v.get("thumbnail") or {}).get("musicThumbnailRenderer") or {})
                              .get("thumbnail") or {}).get("thumbnails") or []
                    thumb = (thumbs[-1].get("url") if thumbs else "") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                    found.append({
                        "vidid": vid,
                        "title": title or "?",
                        "author": author,
                        "duration_min": dur or "-",
                        "duration_sec": _dur_sec(dur),
                        "thumb": thumb,
                    })
                    return
                _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    _walk(data)
    return found[0] if found else None


def _dur_sec(dur):
    parts = [int(x) for x in re.findall(r"\d+", dur or "")]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts))) if parts else 0


def _search(query):
    """YouTube search via engine ytmusic lokal (API sendiri) → yt-search-python → yt-dlp flat."""
    try:
        hit = _ytm_search(query)
        if hit and hit["duration_sec"] > 0:
            return hit
    except Exception:
        pass
    try:
        hit = _ytsp_search(query)
        if hit:
            return hit
    except Exception:
        pass

    import yt_dlp

    opts = {"quiet": True, "default_search": "ytsearch1",
            "skip_download": True, "extract_flat": True}
    with yt_dlp.YoutubeDL(opts) as y:
        data = y.extract_info(f"ytsearch1:{query}", download=False)
    entries = data.get("entries") or []
    if not entries:
        return None
    e = entries[0]
    dur = int(e.get("duration") or 0)
    return {
        "vidid": e.get("id"),
        "title": e.get("title", "?"),
        "author": e.get("uploader") or e.get("channel") or "-",
        "duration_min": f"{dur // 60}:{dur % 60:02d}" if dur else "-",
        "duration_sec": dur,
        "thumb": f"https://i.ytimg.com/vi/{e.get('id')}/hqdefault.jpg",
    }


async def _download_ytm(vid, video):
    """Engine lokal ytmusic (127.0.0.1:8100) — stream langsung ke file cache.
    Return (path, False) atau None kalau server tidak ada / gagal.

    CATATAN: endpoint /watch di engine cuma menyajikan format audio-only
    (models/Youtube.go milih `audioOnly`). Jadi untuk vplay (video=True)
    engine ini DILEWATI — kalau dipakai, file audio tersimpan sebagai .mp4
    dan pytgcalls gagal karena tidak ada stream video.
    """
    if video:
        return None
    base = os.getenv("YTM_URL", "http://127.0.0.1:8100")
    import aiohttp

    cache = os.path.join(CACHE_DIR, f"{vid}.{'mp4' if video else 'm4a'}")
    if os.path.exists(cache) and os.path.getsize(cache) > 10000:
        return cache, False
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180)) as sess:
            async with sess.get(f"{base}/watch", params={"v": vid},
                                headers={"User-Agent": "selfbot", "X-API-Key": os.getenv("YTM_API_KEY", "")}) as r:
                if r.status != 200:
                    return None
                with open(cache, "wb") as f:
                    async for chunk in r.content.iter_chunked(1 << 16):
                        f.write(chunk)
        if os.path.getsize(cache) < 10000:
            return None
        return cache, False
    except Exception as e:
        print(f"ytm fail: {e!r}")
        return None


def _download(vid, video):
    """yt-dlp dengan params persis TgMusicBot (internal/downloader/youtube.go).

    Audio: opus dulu (lebih enteng buat VC). Video: <=720p merge mkv.
    Fragmen paralel + retry cepat biar download gak makan waktu.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    ext = "mkv" if video else "m4a"
    cache = os.path.join(CACHE_DIR, f"{vid}.{ext}")
    # ambang 10000: jangan percaya file kecil (mis. body JSON error 45 byte
    # yang dulu sempat tersimpan sebagai .mp4)
    if os.path.exists(cache) and os.path.getsize(cache) > 10000:
        return cache, True

    cookies = os.path.normpath(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "cookies.txt"))
    out_tmpl = cache if video else os.path.join(CACHE_DIR, "%(id)s.%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-warnings", "--quiet", "--geo-bypass",
        # TANPA --continue: resume ke googlevideo sering kena HTTP 416
        # (stream session expired) — mulai fresh tiap kali, --no-part.
        "--no-part",
        "--concurrent-fragments", "6",
        "--socket-timeout", "10",
        "--throttled-rate", "100K", "--retry-sleep", "1",
        "--no-write-thumbnail", "--no-write-info-json",
        "--no-embed-metadata", "--no-embed-chapters", "--no-embed-subs",
        "--extractor-args", "youtube:player_js_version=actual",
        "-o", out_tmpl,
    ]
    if video:
        cmd += ["-f", "bestvideo[height<=720]+bestaudio/best[height<=720]",
                "--merge-output-format", "mkv"]
    else:
        cmd += ["-f", "bestaudio[acodec=opus]/bestaudio[ext=m4a]/bestaudio"]
    if os.path.isfile(cookies):
        cmd += ["--cookies", cookies]
    cmd += ["--no-playlist", "--force-ipv4",
            f"https://www.youtube.com/watch?v={vid}",
            "--print", "after_move:filepath"]
    import subprocess
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0 and "416" in (r.stderr or ""):
        # 416 = file parsial sebelumnya meracuni range request — buang lalu
        # coba sekali lagi dari nol.
        import glob as _g
        for junk in _g.glob(os.path.join(CACHE_DIR, f"{vid}.*")):
            try:
                os.remove(junk)
            except OSError:
                pass
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    printed = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
    if r.returncode != 0:
        raise RuntimeError(f"ytdlp fail: {r.stderr[-200:] if r.stderr else 'no file'}")
    if printed and os.path.isfile(printed[-1]) and os.path.getsize(printed[-1]) > 10000:
        return printed[-1], True
    # audio: cari hasil dengan ekstensi apa pun
    import glob
    for cand in sorted(glob.glob(os.path.join(CACHE_DIR, f"{vid}.*")), key=os.path.getsize, reverse=True):
        if os.path.getsize(cand) > 10000:
            return cand, True
    raise RuntimeError(f"ytdlp fail: output tidak ketemu ({vid})")


def _wrap(text: str, width: int = 35) -> str:
    """Pecah teks panjang jadi beberapa baris biar gak terpotong di sel tabel."""
    text = (text or "-").strip()
    if len(text) <= width:
        return text
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        out.append(line)
    return "\n".join(out)


class Music(Module):
    name = "Music Assistant"
    cmds = "play|vplay <judul> | skip | stop"
    desc = {
        "play <judul>": "Putar AUDIO di VC.",
        "vplay <judul>": "Putar VIDEO di VC.",
        "skip": "Lewati lagu.",
        "stop": "Stop & keluar VC.",
        "e.g.": "play melukis senja",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.call = None
        self.chat = None      # chat_id VC aktif
        self.current = {}     # chat_id -> info now playing (ala db[chat_id][0])
        self.queues = {}      # chat_id -> [info, ...] PENDING aja
        self._last_info = {}  # chat_id -> info track terakhir (buat autoplay)
        self._auto_pref = {}  # chat_id -> track autoplay yang udah di-prefetch
        self.cards = {}       # chat_id -> Message kartu fallback
        self.np_msg = None    # kartu rich inline terakhir

    # ── chat aktif: VC aktif ATAU ada lagu lagi diproses di chat itu ──

    def _active(self, chat_id):
        return self.chat == chat_id or chat_id in self.current or chat_id in self.queues

    # ── core/call.py: pytgcalls + StreamEnded → auto-next ──────

    async def _call(self):
        if self.call is None:
            from pytgcalls import PyTgCalls
            from pytgcalls import types as pt

            self.call = PyTgCalls(self.client.assistant)

            @self.call.on_update()
            async def _on_update(_, update):
                if isinstance(update, pt.StreamEnded):
                    await self._skip(update.chat_id, by="auto")
                elif isinstance(update, pt.ChatUpdate) and update.status in (
                    pt.ChatUpdate.Status.KICKED,
                    pt.ChatUpdate.Status.LEFT_GROUP,
                    pt.ChatUpdate.Status.CLOSED_VOICE_CHAT,
                ):
                    self._reset(update.chat_id)
                    await self._del_card(update.chat_id)

            await self.call.start()
        return self.call

    # ── utils/stream/queue.py: put_queue / clear ───────────────

    def put_queue(self, chat_id, info):
        info["qid"] = os.urandom(4).hex()
        q = self.queues.setdefault(chat_id, [])
        q.append(info)
        return len(q)

    def _reset(self, chat_id):
        self.queues.pop(chat_id, None)
        self.current.pop(chat_id, None)
        if self.chat == chat_id:
            self.chat = None

    # ── skip / stop (ala admins/callback.py) ───────────────────

    async def _skip(self, chat_id, by=None):
        self.current.pop(chat_id, None)
        q = self.queues.get(chat_id) or []
        if not q:
            # queue habis → autoplay (mix dari engine sendiri) sebelum keluar
            if await self._autoplay_fill(chat_id):
                return await self._stream(None, chat_id, self.queues[chat_id].pop(0))
            # autoplay gagal/mati → keluar VC diam-diam
            with contextlib.suppress(Exception):
                if self.call:
                    await self.call.leave_call(chat_id)
            self._reset(chat_id)
            await self._del_card(chat_id)
            return
        await self._stream(None, chat_id, q.pop(0))

    async def _autoplay_fill(self, chat_id) -> bool:
        """Isi queue dari autoplay (mix/radio) saat queue habis. False = gagal/mati."""
        if os.getenv("AUTOPLAY", "1").lower() in ("0", "false", "off"):
            return False
        # hasil prefetch (kalau sempat) dipakai duluan -> skip instan
        pre = self._auto_pref.pop(chat_id, None)
        if pre and pre.get("path"):
            self.put_queue(chat_id, pre)
            return True
        last = self._last_info.get(chat_id)
        if not last:
            return False
        try:
            from selfbot.youtube import get_autoplay

            tracks = await asyncio.wait_for(get_autoplay(last["vidid"]), timeout=25)
        except Exception as e:
            self.logger.warning(f"autoplay gagal: {e!r}")
            return False
        for t in tracks:
            t["video"] = last.get("video", False)
            t["req"] = "Autoplay"
            self.put_queue(chat_id, t)
        return bool(self.queues.get(chat_id))

    async def _leave(self, chat_id):
        with contextlib.suppress(Exception):
            if self.call:
                await self.call.leave_call(chat_id)
        self._reset(chat_id)
        await self._del_card(chat_id)

    # ── utils/stream/stream.py: fetch + join_call ──────────────

    async def _stream(self, event, chat_id, info):
        # Engine ala TgMusicBot: download file dulu (ytm /watch → yt-dlp
        # tuning TgMusicBot), baru di-stream ke VC. Tanpa resolve URL.
        dest = None
        try:
            og = await _download_ytm(info["vidid"], info["video"])
            if og:
                dest, direct = og
            else:
                dest, direct = await asyncio.to_thread(_download, info["vidid"], info["video"])
        except Exception as e:
            self.logger.warning(f"download gagal: {e!r}")
            await self._edit(event, f"» ᴅᴏᴡɴʟᴏᴀᴅ ғᴀɪʟᴇᴅ\n**ᴇʀʀᴏʀ :** `{e}`")
            q = self.queues.get(chat_id) or []
            if q:
                await self._stream(None, chat_id, q.pop(0))
            else:
                await self._leave(chat_id)
            return
        info["path"] = dest

        from pytgcalls.types import MediaStream
        stream = MediaStream(
            dest,
            audio_flags=MediaStream.Flags.REQUIRED,
            video_flags=MediaStream.Flags.REQUIRED if info["video"] else MediaStream.Flags.IGNORE,
        )
        try:
            await (await self._call()).play(chat_id, stream)
        except Exception as e:
            self.logger.warning(f"play gagal: {e!r}")
            await self._edit(event, f" VC: <code>{e}</code>")
            q = self.queues.get(chat_id) or []
            if q:
                await self._stream(None, chat_id, q.pop(0))
            else:
                await self._leave(chat_id)
            return

        self.chat = chat_id
        self.current[chat_id] = info
        self._last_info[chat_id] = info
        await self._np_card(chat_id, info, event)
        # prefetch: download lagu berikutnya di belakang
        q = self.queues.get(chat_id) or []
        if q and not q[0].get("path"):
            asyncio.ensure_future(self._prefetch(q[0]))
        elif not q and not info.get("video"):
            # queue kosong -> prefetch track autoplay berikutnya
            # biar skip langsung joss tanpa nunggu download
            asyncio.ensure_future(self._prefetch_autoplay(chat_id))

    async def _prefetch_autoplay(self, chat_id):
        """Download track autoplay berikutnya di belakang (queue kosong)."""
        if os.getenv("AUTOPLAY", "1").lower() in ("0", "false", "off"):
            return
        last = self._last_info.get(chat_id)
        if not last:
            return
        try:
            from selfbot.youtube import get_autoplay

            tracks = await asyncio.wait_for(get_autoplay(last["vidid"]), timeout=25)
            if not tracks:
                return
            t = tracks[0]
            t["video"] = last.get("video", False)
            t["req"] = "Autoplay"
            if not t.get("path"):
                og = await _download_ytm(t["vidid"], False)
                if og:
                    t["path"] = og[0]
                else:
                    t["path"], _ = await asyncio.to_thread(
                        _download, t["vidid"], t["video"]
                    )
            self._auto_pref[chat_id] = t
        except Exception as e:
            self.logger.warning(f"prefetch autoplay gagal: {e!r}")

    async def _prefetch(self, info):
        video = bool(info.get("video"))
        with contextlib.suppress(Exception):
            og = await _download_ytm(info["vidid"], video)
            if og:
                dest, _ = og
            else:
                dest, _ = await asyncio.to_thread(_download, info["vidid"], video)
            info["path"] = dest
            self.logger.info(f"music: prefetch OK ({info["title"]})")

    # ── utils/rich_stream.py: NP & queue rich card ─────────────

    async def _np_card(self, chat_id, info, event):
        await self._del_card(chat_id)
        pending = len(self.queues.get(chat_id, []))
        pos = f" • antrian: {pending}" if pending else ""
        done = False
        try:
            from selfbot import rp
            from pyrogram.enums import ButtonStyle as BS
            from selfbot.emo_prem import ce

            trows = [
                [rp.table_cell([rp.bold(" Info Lagu")], is_header=True, align="left"),
                 rp.table_cell([rp.bold("Detail")], is_header=True, align="center")],
                [rp.table_cell([" Judul"], align="left"),
                 rp.table_cell(_wrap(info["title"]), align="center")],
                [rp.table_cell([" Durasi"], align="left"),
                 rp.table_cell(info["duration_min"], align="center")],
                [rp.table_cell([" Channel"], align="left"),
                 rp.table_cell(info["author"], align="center")],
                [rp.table_cell([" Mode"], align="left"),
                 rp.table_cell(f"{'Video' if info['video'] else 'Audio'}{pos}", align="center")],
            ]
            blocks = [
                rp.heading([rp.marked(rp.bold("Started Streaming"))], size=2),
                rp.table(trows, bordered=True, striped=True, compact=False),
                rp.buttons(
                    rp.btn("‣‣I", callback_data=b"music:skip", style=BS.PRIMARY),
                    rp.btn("▢", callback_data=b"music:stop", style=BS.DANGER),
                    rp.btn("Tutup", callback_data=b"music:close", style=BS.DANGER),
                ),
            ]
            done = await self.send_rich_blocks(event, blocks, query_prefix="music", chat_id=chat_id)
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"rich card gagal: {e!r}")
        if not done:
            caption = (f"Started Streaming\n\n‣ **Title :** {_wrap(info["title"])}\n"
                       f"‣ **Duration :** `{info['duration_min']}`\n"
                       f"‣ **Channel :** {info['author']}\n"
                       f"‣ **Mode :** {'Video' if info['video'] else 'Audio'}{pos}")
            kb = self._kb()
            try:
                sent = await self.client.app.send_message(chat_id, caption, reply_markup=kb)
                self.cards[chat_id] = sent
            except Exception as e:
                self.logger.warning(f"card teks gagal: {e!r}")
        if event is not None:
            with contextlib.suppress(Exception):
                await event.delete()

    async def _queue_card(self, chat_id, info, position):
        """Kartu antrian: caption + ▶ PlayNow +  Close."""
        try:
            from selfbot import rp
            from pyrogram.enums import ButtonStyle as BS
            from selfbot.emo_prem import ce

            trows = [
                [rp.table_cell([rp.bold(" Info Lagu")], is_header=True, align="left"),
                 rp.table_cell([rp.bold("Antrian")], is_header=True, align="center")],
                [rp.table_cell([" Judul"], align="left"),
                 rp.table_cell(_wrap(info["title"]), align="center")],
                [rp.table_cell([" Durasi"], align="left"),
                 rp.table_cell(info["duration_min"], align="center")],
                [rp.table_cell([" Posisi"], align="left"),
                 rp.table_cell(f"#{position}", align="center")],
            ]
            blocks = [
                rp.heading([rp.marked(rp.bold("Added to Queue"))], size=2),
                rp.table(trows, bordered=True, striped=True, compact=False),
                rp.buttons(
                    rp.btn("Play", callback_data=f"music:playnow:{info['qid']}".encode(), style=BS.SUCCESS),
                    rp.btn("Tutup", callback_data=b"music:close", style=BS.DANGER),
                ),
            ]
            return await self.send_rich_blocks(None, blocks, query_prefix="music", chat_id=chat_id)
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"queue rich gagal: {e!r}")
        with contextlib.suppress(Exception):
            await self.client.app.send_message(
                chat_id, f"Added to Queue at {position}\n\n‣ **Title :** {_wrap(info["title"])}\n"
                         f"‣ **Duration :** `{info['duration_min']}`")

    @staticmethod
    def _kb():
        from pyrogram.types import InlineKeyboardButton as IKB, InlineKeyboardMarkup as IKM
        return IKM([[
            IKB("‣‣I", callback_data="music:skip"),
            IKB("▢", callback_data="music:stop"),
            IKB("Tutup", callback_data="music:close"),
        ]])

    async def _del_card(self, chat_id):
        msg = self.cards.pop(chat_id, None)
        np_msg = self.np_msg
        if np_msg:
            msg = np_msg
            self.np_msg = None
        if msg:
            with contextlib.suppress(Exception):
                await self.client.app.delete_messages(chat_id, [msg.id], revoke=True)

    async def _edit(self, msg, text):
        if msg:
            with contextlib.suppress(Exception):
                await msg.edit_text(text)

    async def _status(self, event, text):
        if event is None:
            return
        with contextlib.suppress(Exception):
            return await event.reply(text)

    # ── plugins/play/play.py: command handler ──────────────────

    @handler(filters.regex(MUSIC_PATTERN), 1)
    async def on_message_out(self, event: Message):
        action = self.message_text(event).strip().split()[0].lower()
        m = MUSIC_PATTERN.match(self.message_text(event).strip())
        query = (m.group(1) or "").strip() if m else ""
        chat_id = event.chat.id
        if action == "skip":
            if not self._active(chat_id):
                return await self._status(event, "» ɢᴀᴋ ᴀᴅᴀ ʏɢ ᴅɪᴘᴜᴛᴀʀ.")
            return await self._skip(chat_id)
        if action in ("stop", "end"):
            return await self._leave(chat_id)
        # play / vplay
        if not query:
            return await self._status(event, "» ᴡʜᴀᴛ ᴅᴏ ʏᴏᴜ ᴡᴀɴɴᴀ ᴘʟᴀʏ ?")
        mystic = await self._status(event, " sᴇᴀʀᴄʜɪɴɢ ᴏɴ ʏᴏᴜᴛᴜʙᴇ...")
        try:
            details = await asyncio.wait_for(asyncio.to_thread(_search, query), timeout=60)
            if not details:
                return await self._edit(mystic, "» ғᴀɪʟᴇᴅ ᴛᴏ ᴘʀᴏᴄᴇss ǫᴜᴇʀʏ, ᴛʀʏ ᴘʟᴀʏɪɴɢ ᴀɢᴀɪɴ...")
        except Exception as e:
            return await self._edit(mystic, f"» sᴏᴍᴇᴛʜɪɴɢ ᴡᴇɴᴛ ᴡʀᴏɴɢ\n**ᴇʀʀᴏʀ :** `{e}`")
        if details["duration_sec"] > DURATION_LIMIT * 60:
            return await self._edit(mystic, f"» ᴛʀᴀᴄᴋ ʟᴏɴɢᴇʀ ᴛʜᴀɴ {DURATION_LIMIT} ᴍɪɴᴜᴛᴇs ᴀʀᴇ ɴᴏᴛ ᴀʟʟᴏᴡᴇᴅ.")
        info = dict(details)
        info["video"] = action == "vplay"
        info["req"] = event.from_user.first_name if event.from_user else "-"

        if self._active(chat_id):
            # put_queue + send_queue_rich (ala _announce_queue)
            position = self.put_queue(chat_id, info)
            if mystic:
                with contextlib.suppress(Exception):
                    await mystic.delete()
            await self._queue_card(chat_id, info, position)
            return
        if mystic:
            with contextlib.suppress(Exception):
                await mystic.delete()
        await self._stream(event, chat_id, info)

    # ── admins/callback.py: tombol ─────────────────────────────

    @handler(_cb, 1)
    async def on_inline_callback(self, event):
        data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
        action = data.split(":", 1)[1]
        # chat dari kartu (pesan normal) dulu, fallback ke VC aktif
        chat_id = None
        if getattr(event, "message", None) and getattr(event.message, "chat", None):
            chat_id = event.message.chat.id
        chat_id = chat_id or self.chat

        if action == "close":
            with contextlib.suppress(Exception):
                await event.answer()
            # Rich inline: event.message=None → delete via inline_message_id
            if not getattr(event, "message", None) and getattr(
                event, "inline_message_id", None
            ):
                try:
                    cid, mid = self.ids(event.inline_message_id)
                except Exception:
                    cid, mid = chat_id, None
                if cid and mid:
                    with contextlib.suppress(Exception):
                        await self.client.app.delete_messages(cid, mid)
                if chat_id:
                    self.cards.pop(chat_id, None)
                    self.np_msg = None
                return
            with contextlib.suppress(Exception):
                await event.message.delete()
            if chat_id:
                self.cards.pop(chat_id, None)
                if self.np_msg:
                    self.np_msg = None
            return
        if chat_id is None:
            return await self._answer(event, "Gak ada lagu yang diputar.")

        if action == "skip":
            await self._answer(event, "Stream skipped")
            await self._skip(chat_id)
        elif action == "stop":
            await self._answer(event, "Stream ended")
            await self._leave(chat_id)
        elif action.startswith("playnow:"):
            # PlayNow: cabut dr pending, langsung muter
            qid = action.split(":", 1)[1]
            # hapus kartu queue ini (rich inline: event.message=None)
            if getattr(event, "inline_message_id", None):
                with contextlib.suppress(Exception):
                    cid, mid = self.ids(event.inline_message_id)
                    await self.client.app.delete_messages(cid, mid)
            elif getattr(event, "message", None):
                with contextlib.suppress(Exception):
                    await event.message.delete()
            q = self.queues.get(chat_id) or []
            idx = next((i for i, it in enumerate(q) if it.get("qid") == qid), None)
            if idx is None:
                return await self._answer(event, "Lagu gak ketemu di antrian.", alert=True)
            item = q.pop(idx)
            await self._answer(event, "▶ Playing now...")
            await self._stream(None, chat_id, item)

    @staticmethod
    async def _answer(event, text, alert=False):
        with contextlib.suppress(Exception):
            await event.answer(text, show_alert=alert)
