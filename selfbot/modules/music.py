"""Music module — port arsitektur ShrutixMusic (NoxxOP).

Flow ala plugins/play/play.py + utils/stream/stream.py:
  searching → (queue card rich + PlayNow) | download dulu → join VC → NP rich card
Engine download: ShrutiAPI + cache lokal downloads/{id}.m4a (ala Youtube.py).
Auto-next via pytgcalls StreamEnded (core/call.py).
Command (di grup, tanpa prefix): play <judul> | vplay <judul> | skip | stop
"""
import asyncio
import contextlib
import os
import re
import shutil

from pyrogram import filters
from pyrogram.types import CallbackQuery, InputMediaPhoto, Message

from selfbot.listener import handler
from selfbot.module import Module

MUSIC_PATTERN = re.compile(r"^(?:play|vplay|skip|stop|end)(?:\s+([\s\S]+))?$", re.IGNORECASE)
DURATION_LIMIT = 90  # menit
SHRUTI = "https://api.shrutibots.in"
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "downloads")


async def _cb(flt, event):
    if not isinstance(event, CallbackQuery):
        return False
    data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
    return bool(re.match(r"^music:(skip|stop|close|playnow:[0-9a-f]{8})$", data))


def _search(query):
    """YouTube search via yt-dlp (flat) → dict track ala YouTube.track."""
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


def _download(vid, video):
    """ShrutiAPI ala ShrutixMusic.Youtube._download_media — cache lokal."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache = os.path.join(CACHE_DIR, f"{vid}.{'mp4' if video else 'm4a'}")
    if os.path.exists(cache) and os.path.getsize(cache) > 0:
        return cache, True
    key = os.getenv("SHRUTI_API_KEY", "")
    if not key:
        raise RuntimeError("SHRUTI_API_KEY kosong")
    import urllib.request

    url = f"{SHRUTI}/download?url={vid}&type={'video' if video else 'audio'}&api_key={key}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as r, open(cache, "wb") as f:
        shutil.copyfileobj(r, f)
    if os.path.getsize(cache) < 10000:
        with contextlib.suppress(Exception):
            os.remove(cache)
        raise RuntimeError("shruti: file kekecilan")
    return cache, True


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
        self.chat = None
        self.queues = {}   # chat_id -> [info, ...] (index 0 = now playing)
        self.cards = {}    # chat_id -> Message kartu
        self.np_msg = None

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
                    self.queues.pop(update.chat_id, None)
                    self.chat = None if self.chat == update.chat_id else self.chat
                    await self._del_card(update.chat_id)

            await self.call.start()
        return self.call

    # ── utils/stream/queue.py: put_queue / clear ───────────────

    async def put_queue(self, chat_id, info, position=None):
        q = self.queues.setdefault(chat_id, [])
        info["qid"] = os.urandom(4).hex()
        q.append(info)
        return len(q)

    async def _clear(self, chat_id):
        self.queues.pop(chat_id, None)
        if self.chat == chat_id:
            self.chat = None
        await self._del_card(chat_id)

    # ── skip / stop (ala admins/callback.py) ───────────────────

    async def _skip(self, chat_id, by=None):
        q = self.queues.get(chat_id) or []
        if q:
            q.pop(0)
        if not q:
            if by != "auto":
                with contextlib.suppress(Exception):
                    await self.client.app.send_message(
                        chat_id, "➻ sᴛʀᴇᴀᴍ sᴋɪᴘᴘᴇᴅ 🥺\n\n**» ɴᴏ ᴍᴏʀᴇ ǫᴜᴇᴜᴇᴅ ᴛʀᴀᴄᴋs, ʟᴇᴀᴠɪɴɢ ᴠɪᴅᴇᴏᴄʜᴀᴛ.**")
            with contextlib.suppress(Exception):
                if self.call:
                    await self.call.leave_call(chat_id)
            await self._clear(chat_id)
            return
        await self._stream(None, chat_id, q[0])

    async def _leave(self, chat_id):
        with contextlib.suppress(Exception):
            if self.call:
                await self.call.leave_call(chat_id)
        await self._clear(chat_id)

    # ── utils/stream/stream.py: fetch + join_call + put_queue ──

    async def _stream(self, event, chat_id, info):
        # _fetch: download DULU sebelum join call (ala Shrutix)
        try:
            dest, direct = await asyncio.to_thread(_download, info["vidid"], info["video"])
        except Exception as e:
            self.logger.warning(f"download gagal: {e!r}")
            await self._edit(event, f"» ᴅᴏᴡɴʟᴏᴀᴅ ғᴀɪʟᴇᴅ\n**ᴇʀʀᴏʀ :** `{e}`")
            q = self.queues.get(chat_id) or []
            with contextlib.suppress(Exception):
                if q and q[0] is info:
                    q.pop(0)
                if q:
                    await self._stream(None, chat_id, q[0])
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
            await self._edit(event, f"❌ VC: <code>{e}</code>")
            await self._leave(chat_id)
            return

        self.chat = chat_id
        q = self.queues.get(chat_id) or []
        await self._np_card(chat_id, info, event)
        # prefetch: download lagu berikutnya di belakang
        nxt = q[1] if len(q) > 1 else None
        if nxt and not nxt.get("path"):
            asyncio.ensure_future(self._prefetch(nxt))

    async def _prefetch(self, info):
        with contextlib.suppress(Exception):
            dest, _ = await asyncio.to_thread(_download, info["vidid"], False)
            info["path"] = dest
            self.logger.info(f"music: prefetch OK ({info['title'][:40]})")

    # ── utils/rich_stream.py: NP & queue rich card ─────────────

    async def _np_card(self, chat_id, info, event):
        await self._del_card(chat_id)
        q = self.queues.get(chat_id, [])
        pos = f" • antrian: {len(q) - 1}" if len(q) > 1 else ""
        done = False
        try:
            import richpyro as rp
            from pyrogram.enums import ButtonStyle as BS
            from selfbot.methods.format import ce

            media = rp.photo_media(info["thumb"])
            blocks = [
                rp.photo_block(media),
                rp.heading([ce("emo_now", "🎙"), " ", rp.bold("Started Streaming")], size=2),
                rp.para([ce("emo_klip", "🎵"), " ", rp.bold(info["title"])]),
                rp.para([ce("emo_uptime", "⏱"), f" {info['duration_min']}  •  ",
                         ce("emo_profil", "🥸"), f" {info['author']}  •  ",
                         ce("emo_mode", "⚙️"), f" {'Video' if info['video'] else 'Audio'}{pos}"]),
                rp.buttons(
                    rp.btn("‣‣I", callback_data=b"music:skip", style=BS.PRIMARY),
                    rp.btn("▢", callback_data=b"music:stop", style=BS.DANGER),
                    rp.btn([ce("emo_tutup", "❌")], callback_data=b"music:close", style=BS.DANGER),
                ),
            ]
            done = await self.send_rich_blocks(event, blocks, query_prefix="music", chat_id=chat_id)
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"rich card gagal: {e!r}")
        if not done:
            caption = (f"➻ sᴛᴀʀᴛᴇᴅ sᴛʀᴇᴀᴍɪɴɢ\n\n‣ **ᴛɪᴛʟᴇ :** {info['title'][:40]}\n"
                       f"‣ **ᴅᴜʀᴀᴛɪᴏɴ :** `{info['duration_min']}`\n"
                       f"‣ **ᴄʜᴀɴɴᴇʟ :** {info['author']}\n"
                       f"‣ **ᴍᴏᴅᴇ :** {'Video' if info['video'] else 'Audio'}{pos}")
            kb = self._kb()
            try:
                sent = await self.client.app.send_photo(chat_id, info["thumb"], caption=caption, reply_markup=kb)
                self.cards[chat_id] = sent
            except Exception as e:
                self.logger.warning(f"card foto gagal: {e!r}")
                try:
                    sent = await self.client.app.send_message(chat_id, caption, reply_markup=kb)
                    self.cards[chat_id] = sent
                except Exception as e2:
                    self.logger.warning(f"card teks gagal: {e2!r}")
        if event is not None:
            with contextlib.suppress(Exception):
                await event.delete()

    async def _queue_card(self, chat_id, info, position):
        """send_queue_rich ala Shrutix: caption + ▶️ PlayNow + Skip/End."""
        try:
            import richpyro as rp
            from pyrogram.enums import ButtonStyle as BS
            from selfbot.methods.format import ce

            media = rp.photo_media(info["thumb"])
            blocks = [
                rp.photo_block(media),
                rp.heading([ce("emo_net", "➕"), " ", rp.bold("Added to Queue")], size=2),
                rp.para([ce("emo_klip", "🎵"), " ", rp.bold(info["title"])]),
                rp.para([f"‣ **ᴘᴏsɪsɪ :** #{position}  •  ",
                         ce("emo_uptime", "⏱"), f" {info['duration_min']}"]),
                rp.buttons(
                    rp.btn([ce("emo_cash", "▶️")], callback_data=f"music:playnow:{info['qid']}".encode(), style=BS.SUCCESS),
                    rp.btn("‣‣I", callback_data=b"music:skip", style=BS.PRIMARY),
                    rp.btn("▢", callback_data=b"music:stop", style=BS.DANGER),
                ),
            ]
            return await self.send_rich_blocks(None, blocks, query_prefix="music", chat_id=chat_id)
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"queue rich gagal: {e!r}")
        with contextlib.suppress(Exception):
            await self.client.app.send_message(
                chat_id, f"➻ ᴀᴅᴅᴇᴅ ᴛᴏ ǫᴜᴇᴜᴇ ᴀᴛ {position}\n\n‣ **ᴛɪᴛʟᴇ :** {info['title'][:40]}\n"
                         f"‣ **ᴅᴜʀᴀᴛɪᴏɴ :** `{info['duration_min']}`")

    @staticmethod
    def _kb():
        from pyrogram.types import InlineKeyboardButton as IKB, InlineKeyboardMarkup as IKM
        return IKM([[
            IKB("‣‣I", callback_data="music:skip"),
            IKB("▢", callback_data="music:stop"),
            IKB("❌", callback_data="music:close"),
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
            if self.chat != chat_id:
                return await self._status(event, "» ɢᴀᴋ ᴀᴅᴀ ʏɢ ᴅɪᴘᴜᴛᴀʀ.")
            return await self._skip(chat_id)
        if action in ("stop", "end"):
            await self._leave(chat_id)
            return await self._status(event, "➻ sᴛʀᴇᴀᴍ ᴇɴᴅᴇᴅ/sᴛᴏᴘᴘᴇᴅ ❄\n└ ᴀssɪsᴛᴀɴᴛ ᴋᴇʟᴜᴀʀ ᴠᴄ.")
        # play / vplay
        if not query:
            return await self._status(event, "» ᴡʜᴀᴛ ᴅᴏ ʏᴏᴜ ᴡᴀɴɴᴀ ᴘʟᴀʏ ?")
        mystic = await self._status(event, "🔎 sᴇᴀʀᴄʜɪɴɢ ᴏɴ ʏᴏᴜᴛᴜʙᴇ...")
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

        q = self.queues.get(chat_id) or []
        if self.chat == chat_id and q:
            # put_queue + send_queue_rich (ala _announce_queue)
            position = await self.put_queue(chat_id, info)
            await self._edit(mystic, f"➻ ᴀᴅᴅᴇᴅ ᴛᴏ ǫᴜᴇᴜᴇ ᴀᴛ {position}")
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
        chat_id = self.chat

        if action == "close":
            with contextlib.suppress(Exception):
                await event.answer()
            with contextlib.suppress(Exception):
                await event.message.delete()
            return
        if chat_id is None:
            return await self._answer(event, "Gak ada lagu yang diputar.")

        if action == "skip":
            await self._answer(event, "sᴛʀᴇᴀᴍ sᴋɪᴘᴘᴇᴅ 🥺")
            await self._skip(chat_id)
        elif action == "stop":
            await self._answer(event, "sᴛʀᴇᴀᴍ ᴇɴᴅᴇᴅ ❄")
            await self._leave(chat_id)
            with contextlib.suppress(Exception):
                await self.client.app.send_message(chat_id, "➻ sᴛʀᴇᴀᴍ ᴇɴᴅᴇᴅ/sᴛᴏᴘᴘᴇᴅ ❄\n└ ᴀssɪsᴛᴀɴᴛ ᴋᴇʟᴜᴀʀ ᴠᴄ.")
        elif action.startswith("playnow:"):
            # PlayNow|chat_qid ala Shrutix: langsung muter lagu dr antrian
            qid = action.split(":", 1)[1]
            q = self.queues.get(chat_id) or []
            idx = next((i for i, it in enumerate(q) if it.get("qid") == qid), None)
            if idx is None or idx == 0:
                return await self._answer(event, "Lagu udah playing." if idx == 0 else "Lagu gak ketemu.", alert=True)
            item = q.pop(idx)
            q.insert(0, item)
            await self._answer(event, "▶️ Playing now...")
            await self._stream(None, chat_id, item)

    @staticmethod
    async def _answer(event, text, alert=False):
        with contextlib.suppress(Exception):
            await event.answer(text, show_alert=alert)
