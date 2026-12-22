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

MUSIC_PATTERN = re.compile(r"^(?:play|vplay|skip|stop|end|pause|resume|loop|mute|unmute|queue)(?:\s+([\s\S]+))?$", re.IGNORECASE)
DURATION_LIMIT = 90  # menit
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "downloads")


async def _cb(flt, event):
    if not isinstance(event, CallbackQuery):
        return False
    data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
    return bool(re.match(r"^music:(skip|stop|close|pause|resume|mute|unmute|loop|playnow:[0-9a-f]{8})$", data))


def _search(query):
    """YouTube search via ytscrape → fallback yt-dlp (flat). Dict track ala YouTube.track."""
    dur_sec = 0
    try:
        from ytscrape import YouTube

        with YouTube() as yt:
            for v in yt.search(query, max_results=1):
                m = re.match(r"(?:(\d+):)?(\d+):(\d+)", v.duration or "")
                if m:
                    parts = [int(x) for x in m.groups() if x is not None]
                    dur_sec = sum(p * 60**i for i, p in enumerate(reversed(parts)))
                return {
                    "vidid": v.video_id,
                    "title": v.title or "?",
                    "author": v.channel or "-",
                    "duration_min": v.duration or "-",
                    "duration_sec": dur_sec,
                    "thumb": v.thumbnail or f"https://i.ytimg.com/vi/{v.video_id}/hqdefault.jpg",
                }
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
    """yt-dlp: dipakai untuk vplay (video) dan sebagai fallback audio."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache = os.path.join(CACHE_DIR, f"{vid}.{'mp4' if video else 'm4a'}")
    # ambang 10000: jangan percaya file kecil (mis. body JSON error 45 byte
    # yang dulu sempat tersimpan sebagai .mp4)
    if os.path.exists(cache) and os.path.getsize(cache) > 10000:
        return cache, True

    # Fallback terakhir: yt-dlp (cookies anti bot-check)
    cookies = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "cookies.txt")
    cookies = os.path.normpath(cookies)
    fmt = "best[ext=mp4]/best" if video else "bestaudio[ext=m4a]/bestaudio/best"
    # %(ext)s: container bisa beda dari yang diminta (m4a→webm dll), jadi
    # resolusi nama file aktual setelah download, jangan asumsikan ekstensi.
    out_tmpl = cache if video else cache.replace(".m4a", ".%(ext)s")
    cmd = ["yt-dlp", "--remote-components", "ejs:github", "-f", fmt,
           "--cookies", cookies, "--no-playlist",
           "-o", out_tmpl,
           f"https://www.youtube.com/watch?v={vid}"]
    import subprocess
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(f"ytdlp fail: {r.stderr[-200:] if r.stderr else 'no file'}")

    if os.path.exists(cache) and os.path.getsize(cache) > 10000:
        return cache, True
    # audio: cari hasil dengan ekstensi apa pun
    import glob
    for cand in sorted(glob.glob(os.path.join(CACHE_DIR, f"{vid}.*")), key=os.path.getsize, reverse=True):
        if os.path.getsize(cand) > 10000:
            return cand, True
    raise RuntimeError(f"ytdlp fail: output tidak ketemu ({vid})")


def _resolve_url(vid, video):
    """Ambil URL stream langsung via `yt-dlp -g` (~6s, tanpa download penuh).

    Coba dulu TANPA solver ejs (jauh lebih cepat — solver remote ejs:github
    nambah ~7s tiap panggilan). Kalau kena JS challenge/bot-check, sekali
    retry pakai ejs.
    """
    cookies = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "cookies.txt")
    cookies = os.path.normpath(cookies)
    fmt = "best[ext=mp4]/best" if video else "bestaudio[ext=m4a]/bestaudio/best"
    base = ["yt-dlp", "-f", fmt,
            "--cookies", cookies, "--no-playlist", "--force-ipv4",
            f"https://www.youtube.com/watch?v={vid}"]
    import subprocess
    import shutil
    ytdlp = shutil.which("yt-dlp") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        ".venv", "bin", "yt-dlp")
    for extra in ([], ["--remote-components", "ejs:github"]):
        cmd = [ytdlp] + extra + base
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except Exception as e:
            print(f"resolve_url fail: {e!r}")
            return None
        if r.returncode == 0:
            lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
            if lines:
                return lines[0]
        print(f"resolve_url fail{'(ejs)' if extra else ''}: {(r.stderr or '')[-200:]}")
    return None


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
        self.cards = {}       # chat_id -> Message kartu fallback
        self.np_msg = None    # kartu rich inline terakhir
        self.loop = set()     # chat_id yang lagi mode loop
        self.muted = set()    # chat_id yang lagi mute (buat toggle)
        self.paused = set()   # chat_id yang lagi pause (buat toggle)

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
        # loop: muter lagu yang sama lagi, sebelum ambil queue/autoplay
        if chat_id in self.loop:
            last = self._last_info.get(chat_id)
            if last:
                return await self._stream(None, chat_id, dict(last))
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
        # Jalur cepat: resolve URL (tanpa download penuh) → langsung stream.
        # Download utuh cuma kalau resolve gagal, biar play tetap jalan.
        dest = None
        via_url = False
        try:
            url = await asyncio.to_thread(_resolve_url, info["vidid"], info["video"])
            if url:
                dest, via_url = url, True
        except Exception as e:
            self.logger.warning(f"resolve url gagal: {e!r}")

        if dest is None:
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
            # URL bisa kedaluwarsa/ditolak — coba sekali pakai file cache.
            if via_url:
                try:
                    dest, _ = await asyncio.to_thread(_download, info["vidid"], info["video"])
                    info["path"] = dest
                    await (await self._call()).play(chat_id, MediaStream(
                        dest,
                        audio_flags=MediaStream.Flags.REQUIRED,
                        video_flags=MediaStream.Flags.REQUIRED if info["video"] else MediaStream.Flags.IGNORE,
                    ))
                except Exception as e2:
                    self.logger.warning(f"play fallback gagal: {e2!r}")
                    await self._edit(event, f" VC: <code>{e2}</code>")
                    q = self.queues.get(chat_id) or []
                    if q:
                        await self._stream(None, chat_id, q.pop(0))
                    else:
                        await self._leave(chat_id)
                    return
            else:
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
                    rp.btn("II" if chat_id not in self.paused else "▷",
                           callback_data=b"music:pause" if chat_id not in self.paused
                           else b"music:resume", style=BS.PRIMARY),
                    rp.btn("▢", callback_data=b"music:stop", style=BS.DANGER),
                ),
            ]
            blocks.append(rp.buttons(
                rp.btn("Mute" if chat_id not in self.muted else "Unmute",
                       callback_data=b"music:mute" if chat_id not in self.muted
                       else b"music:unmute", style=BS.DEFAULT),
                rp.btn("Loop" + (" ON" if chat_id in self.loop else ""),
                       callback_data=b"music:loop", style=BS.DEFAULT),
                rp.btn("Tutup", callback_data=b"music:close", style=BS.DANGER),
            ))
            done = await self.send_rich_blocks(event, blocks, query_prefix="music", chat_id=chat_id)
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"rich card gagal: {e!r}")
        if not done:
            caption = (f" sᴛᴀʀᴛᴇᴅ sᴛʀᴇᴀᴍɪɴɢ\n\n‣ **ᴛɪᴛʟᴇ :** {_wrap(info["title"])}\n"
                       f"‣ **ᴅᴜʀᴀᴛɪᴏɴ :** `{info['duration_min']}`\n"
                       f"‣ **ᴄʜᴀɴɴᴇʟ :** {info['author']}\n"
                       f"‣ **ᴍᴏᴅᴇ :** {'Video' if info['video'] else 'Audio'}{pos}")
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
                chat_id, f" ᴀᴅᴅᴇᴅ ᴛᴏ ǫᴜᴇᴜᴇ ᴀᴛ {position}\n\n‣ **ᴛɪᴛʟᴇ :** {_wrap(info["title"])}\n"
                         f"‣ **ᴅᴜʀᴀᴛɪᴏɴ :** `{info['duration_min']}`")

    @staticmethod
    def _kb():
        from pyrogram.types import InlineKeyboardButton as IKB, InlineKeyboardMarkup as IKM
        return IKM([[
            IKB("‣‣I", callback_data="music:skip"),
            IKB("▢", callback_data="music:stop"),
            IKB("II", callback_data="music:pause"),
        ], [
            IKB("Mute", callback_data="music:mute"),
            IKB("Loop", callback_data="music:loop"),
            IKB("Close", callback_data="music:close"),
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

    # ── kontrol pemutar ala TgMusicBot ─────────────────────────

    async def _ctrl(self, event, chat_id, fn, ok_text, err_text):
        """Jalankan aksi pytgcalls (pause/resume/mute/unmute) + update kartu."""
        try:
            await fn(chat_id)
        except Exception as e:
            return await self._status(event, f"» {err_text}: `{e}`")
        await self._status(event, ok_text)
        # perbarui tombol kartu NP (pause <-> resume, mute <-> unmute)
        info = self.current.get(chat_id) or self._last_info.get(chat_id)
        if info:
            await self._np_card(chat_id, info, None)

    async def _show_queue(self, event, chat_id):
        q = self.queues.get(chat_id) or []
        if not q:
            return await self._status(event, "» ǫᴜᴇᴜᴇ ᴋᴏsᴏɴɢ.")
        cur = self.current.get(chat_id)
        lines = []
        if cur:
            lines.append(f"1. {cur['title']} (sedang diputar)")
        for i, t in enumerate(q, start=2):
            lines.append(f"{i}. {t['title']} — {t.get('duration_min', '-')}")
        loop_tag = " • loop: ON" if chat_id in self.loop else ""
        await self._status(event, "» ǫᴜᴇᴜᴇ\n" + "\n".join(lines) + loop_tag)

    # ── plugins/play/play.py: command handler ──────────────────

    @handler(filters.regex(MUSIC_PATTERN), 1)
    async def on_message_out(self, event: Message):
        action = self.message_text(event).strip().split()[0].lower()
        m = MUSIC_PATTERN.match(self.message_text(event).strip())
        query = (m.group(1) or "").strip() if m else ""
        chat_id = event.chat.id
        if action in ("pause", "resume", "mute", "unmute"):
            if not self._active(chat_id):
                return await self._status(event, "» ɢᴀᴋ ᴀᴅᴀ ʏɢ ᴅɪᴘᴜᴛᴀʀ.")
            call = await self._call()
            fn = {"pause": call.pause, "resume": call.resume,
                  "mute": call.mute, "unmute": call.unmute}[action]
            ok = {"pause": "» ᴘᴀᴜsᴇᴅ.", "resume": "» ʀᴇsᴜᴍᴇᴅ.",
                  "mute": "» ᴍᴜᴛᴇᴅ.", "unmute": "» ᴜɴᴍᴜᴛᴇᴅ."}[action]
            if action == "mute":
                self.muted.add(chat_id)
            elif action == "unmute":
                self.muted.discard(chat_id)
            return await self._ctrl(event, chat_id, fn, ok, "ɢᴀɢᴀʟ")
        if action == "loop":
            if chat_id in self.loop:
                self.loop.discard(chat_id)
                return await self._status(event, "» ʟᴏᴏᴘ ᴏꜰꜰ.")
            self.loop.add(chat_id)
            return await self._status(event, "» ʟᴏᴏᴘ ᴏɴ — ʟᴀɢᴜ ʏɢ sᴀᴍᴀ ᴅɪᴘᴜᴛᴀʀ ᴜʟᴀɴɢ.")
        if action == "queue":
            return await self._show_queue(event, chat_id)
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
            await self._answer(event, "sᴛʀᴇᴀᴍ sᴋɪᴘᴘᴇᴅ ")
            await self._skip(chat_id)
        elif action in ("pause", "resume", "mute", "unmute"):
            call = await self._call()
            fn = {"pause": call.pause, "resume": call.resume,
                  "mute": call.mute, "unmute": call.unmute}[action]
            try:
                await fn(chat_id)
                if action == "pause":
                    self.paused.add(chat_id)
                elif action == "resume":
                    self.paused.discard(chat_id)
                elif action == "mute":
                    self.muted.add(chat_id)
                else:
                    self.muted.discard(chat_id)
                await self._answer(event, "» ok")
                info = self.current.get(chat_id) or self._last_info.get(chat_id)
                if info:
                    await self._np_card(chat_id, info, None)
            except Exception as e:
                await self._answer(event, f"gagal: {e}")
        elif action == "loop":
            if chat_id in self.loop:
                self.loop.discard(chat_id)
                await self._answer(event, "loop off")
            else:
                self.loop.add(chat_id)
                await self._answer(event, "loop on")
            info = self.current.get(chat_id) or self._last_info.get(chat_id)
            if info:
                await self._np_card(chat_id, info, None)
        elif action == "stop":
            await self._answer(event, "sᴛʀᴇᴀᴍ ᴇɴᴅᴇᴅ ")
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
