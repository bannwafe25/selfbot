"""Music module — port arsitektur FallenMusic (AnonymousX1025).

Flow: processing → search → (queue card | streaming card foto + tombol ▷ II ‣‣I ▢)
Auto-next via pytgcalls StreamEnded. Engine download: Sparrow API.
Command (di grup, tanpa prefix): play <judul> | vplay <judul> | skip | stop
"""
import asyncio
import contextlib
import os
import re
import shutil
import tempfile

from pyrogram import filters
from pyrogram.types import CallbackQuery, InlineKeyboardButton as IKB, InlineKeyboardMarkup as IKM
from pyrogram.types import Message

from selfbot.listener import handler
from selfbot.module import Module

MUSIC_PATTERN = re.compile(r"^(?:play|vplay|skip|stop|end)(?:\s+([\s\S]+))?$", re.IGNORECASE)
DURATION_LIMIT = 90  # menit
SPARROW = "https://apisparrow.site"

# Tombol ala FallenMusic.Helpers.inline.buttons
KEYBOARD = IKM([
    [IKB("▷", callback_data="music:resume"), IKB("II", callback_data="music:pause"),
     IKB("‣‣I", callback_data="music:skip"), IKB("▢", callback_data="music:stop")],
    [IKB("❄ ᴄʟᴏsᴇ ❄", callback_data="music:close")],
])


def _cb(flt, event):
    if not isinstance(event, CallbackQuery):
        return False
    data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
    return bool(re.match(r"^music:(resume|pause|skip|stop|close)$", data))


def _search(query):
    """YouTube search via yt-dlp (flat) → (vid, title, author, duration_sec)."""
    import yt_dlp

    opts = {"quiet": True, "default_search": "ytsearch1",
            "skip_download": True, "extract_flat": True}
    with yt_dlp.YoutubeDL(opts) as y:
        data = y.extract_info(f"ytsearch1:{query}", download=False)
    entries = data.get("entries") or []
    if not entries:
        return None
    e = entries[0]
    dur = e.get("duration") or 0
    return (e.get("id"), e.get("title", "?"), e.get("uploader") or e.get("channel") or "-",
            int(dur or 0))


def _download(vid, dest, video):
    """Sparrow API — stream langsung ke dest."""
    key = os.getenv("SPARROW_API_KEY", "")
    if not key:
        raise RuntimeError("SPARROW_API_KEY kosong")
    import urllib.parse
    import urllib.request

    if video:
        url = f"{SPARROW}/stream?id={urllib.parse.quote(vid)}&type=video&api_key={key}"
    else:
        url = f"{SPARROW}/sparrow/play?id={urllib.parse.quote(vid)}&api_key={key}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    if os.path.getsize(dest) < 10000:
        raise RuntimeError("sparrow: file kekecilan")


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
        self.chat = None          # chat_id VC aktif
        self.queues = {}          # chat_id -> [info, ...] (index 0 = now playing)
        self.cards = {}           # chat_id -> Message kartu

    # ── pytgcalls + auto-next ──────────────────────────────────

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

    # ── queue ops (ala FallenMusic.Helpers.queue) ──────────────

    @staticmethod
    def _rm(dest):
        if dest:
            with contextlib.suppress(Exception):
                d = os.path.dirname(dest)
                shutil.rmtree(d, ignore_errors=True) if "music_" in os.path.basename(d) else os.remove(dest)

    async def _clear(self, chat_id):
        """_clear_ ala Fallen: buang semua antrian + file."""
        for it in self.queues.pop(chat_id, []):
            self._rm(it.get("dest"))
        if self.chat == chat_id:
            self.chat = None
        await self._del_card(chat_id)

    async def _skip(self, chat_id, by=None):
        q = self.queues.get(chat_id) or []
        if q:
            head = q.pop(0)
            self._rm(head.get("dest"))
        if not q:
            if by != "auto":
                with contextlib.suppress(Exception):
                    await self.client.app.send_message(
                        chat_id, f"➻ sᴛʀᴇᴀᴍ sᴋɪᴘᴘᴇᴅ 🥺\n\n**» ɴᴏ ᴍᴏʀᴇ ǫᴜᴇᴜᴇᴅ ᴛʀᴀᴄᴋs ɪɴ, ʟᴇᴀᴠɪɴɢ ᴠɪᴅᴇᴏᴄʜᴀᴛ.**")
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

    # ── playback ───────────────────────────────────────────────

    async def _stream(self, event, chat_id, info):
        dest = info.get("dest")
        if not dest or not os.path.exists(dest):
            tmp = tempfile.mkdtemp(prefix="music_")
            dest = os.path.join(tmp, info["vid"].replace(":", "_") + (".mp4" if info["video"] else ".m4a"))
            try:
                await asyncio.to_thread(_download, info["vid"], dest, info["video"])
            except Exception as e:
                self.logger.warning(f"download gagal: {e!r}")
                await self._status(event, f"❌ Download gagal: <code>{e}</code>")
                q = self.queues.get(chat_id) or []
                with contextlib.suppress(Exception):
                    if q and q[0] is info:
                        q.pop(0)
                    if q:
                        await self._stream(None, chat_id, q[0])
                    else:
                        await self._leave(chat_id)
                return
            info["dest"] = dest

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
            await self._status(event, f"❌ VC: <code>{e}</code>")
            await self._leave(chat_id)
            return

        self.chat = chat_id
        q = self.queues.get(chat_id) or []
        await self._card(chat_id, info, event)
        if len(q) > 1 and not q[1].get("dest"):
            asyncio.ensure_future(self._prefetch(q[1]))

    async def _prefetch(self, info):
        with contextlib.suppress(Exception):
            tmp = tempfile.mkdtemp(prefix="music_")
            dest = os.path.join(tmp, info["vid"].replace(":", "_") + ".m4a")
            await asyncio.to_thread(_download, info["vid"], dest, False)
            info["dest"] = dest
            self.logger.info(f"music: prefetch OK ({info['title'][:40]})")

    # ── kartu ala FallenMusic (rich, fallback foto) ────────────

    async def _card(self, chat_id, info, event):
        await self._del_card(chat_id)
        pos = f" • antrian: {len(self.queues.get(chat_id, [])) - 1}" if len(self.queues.get(chat_id, [])) > 1 else ""
        done = False
        try:
            import richpyro as rp
            from pyrogram.enums import ButtonStyle as BS
            from selfbot.methods.format import ce

            rows = [
                [rp.table_cell([ce("emo_klip", "🎵"), " Title"], align="left"),
                 rp.table_cell(info["title"][:40], align="left")],
                [rp.table_cell([ce("emo_profil", "👤"), " Channel"], align="left"),
                 rp.table_cell(info["author"], align="left")],
                [rp.table_cell([ce("emo_mode", "⚙️"), " Mode"], align="left"),
                 rp.table_cell(f"{'Video' if info['video'] else 'Audio'}{pos}", align="left")],
            ]
            blocks = [
                rp.heading([ce("emo_now", "🎙"), " ", rp.bold("Started Streaming")], size=2),
                rp.table(rows, bordered=True, striped=True, compact=False),
                rp.buttons(
                    rp.btn("▷", callback_data=b"music:resume", style=BS.SUCCESS),
                    rp.btn("II", callback_data=b"music:pause", style=BS.SUCCESS),
                    rp.btn("‣‣I", callback_data=b"music:skip", style=BS.SUCCESS),
                    rp.btn("▢", callback_data=b"music:stop", style=BS.DANGER),
                    rp.btn([ce("emo_tutup", "❌")], callback_data=b"music:close", style=BS.DANGER),
                ),
            ]
            done = await self.send_rich_blocks(event, blocks, query_prefix="music", chat_id=chat_id)
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"rich card gagal: {e!r}")
        if not done:
            caption = (f"➻ sᴛᴀʀᴛᴇᴅ sᴛʀᴇᴀᴍɪɴɢ\n\n"
                       f"‣ **ᴛɪᴛʟᴇ :** {info['title'][:40]}\n"
                       f"‣ **ᴄʜᴀɴɴᴇʟ :** {info['author']}\n"
                       f"‣ **ᴍᴏᴅᴇ :** {'Video' if info['video'] else 'Audio'}{pos}")
            thumb = f"https://i.ytimg.com/vi/{info['vid']}/hqdefault.jpg"
            try:
                sent = await self.client.app.send_photo(chat_id, thumb, caption=caption, reply_markup=KEYBOARD)
                self.cards[chat_id] = sent
            except Exception as e:
                self.logger.warning(f"card foto gagal: {e!r}")
                try:
                    sent = await self.client.app.send_message(chat_id, caption, reply_markup=KEYBOARD)
                    self.cards[chat_id] = sent
                except Exception as e2:
                    self.logger.warning(f"card teks gagal: {e2!r}")
        if event is not None:
            with contextlib.suppress(Exception):
                await event.delete()

    async def _del_card(self, chat_id):
        msg = self.cards.pop(chat_id, None)
        np_msg = getattr(self, "np_msg", None)
        if np_msg:
            msg = np_msg
            self.np_msg = None
        if msg:
            with contextlib.suppress(Exception):
                await self.client.app.delete_messages(chat_id, [msg.id], revoke=True)

    async def _status(self, event, text):
        if event is None:
            return
        with contextlib.suppress(Exception):
            await event.reply(text)

    # ── handler command (ala FallenMusic.Modules.play) ─────────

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
        fallen = await self._status(event, "» ᴘʀᴏᴄᴇssɪɴɢ, ᴘʟᴇᴀsᴇ ᴡᴀɪᴛ...")
        try:
            res = await asyncio.wait_for(asyncio.to_thread(_search, query), timeout=60)
            if not res:
                return await self._edit(fallen, "» ғᴀɪʟᴇᴅ ᴛᴏ ᴘʀᴏᴄᴇss ᴏ̨ᴜᴇʀʏ, ᴛʀʏ ᴘʟᴀʏɪɴɢ ᴀɢᴀɪɴ...")
        except Exception as e:
            return await self._edit(fallen, f"» sᴏᴍᴇᴛʜɪɴɢ ᴡᴇɴᴛ ᴡʀᴏɴɢ\n**ᴇʀʀᴏʀ :** `{e}`")
        vid, title, author, dur = res
        if dur > DURATION_LIMIT * 60:
            return await self._edit(fallen, f"» ᴛʀᴀᴄᴋ ʟᴏɴɢᴇʀ ᴛʜᴀɴ {DURATION_LIMIT} ᴍɪɴᴜᴛᴇs ᴀʀᴇ ɴᴏᴛ ᴀʟʟᴏᴡᴇᴅ.")
        info = {"vid": vid, "title": title, "author": author, "video": action == "vplay",
                "dest": None, "req": event.from_user.mention if event.from_user else "-"}
        q = self.queues.setdefault(chat_id, [])
        if self.chat == chat_id and q:
            # put() ala Fallen: masuk antrian + kartu posisi
            q.append(info)
            await self._edit(fallen, f"➻ ᴀᴅᴅᴇᴅ ᴛᴏ ǫᴜᴇᴜᴇ ᴀᴛ {len(q)}\n\n‣ **ᴛɪᴛʟᴇ :** {title[:40]}\n‣ **ᴄʜᴀɴɴᴇʟ :** {author}")
            return
        q.insert(0, info)
        if fallen:
            with contextlib.suppress(Exception):
                await fallen.delete()
        await self._stream(event, chat_id, info)

    async def _edit(self, msg, text):
        if msg:
            with contextlib.suppress(Exception):
                await msg.edit_text(text)
        else:
            await self._status(None, text)


    # ── callback tombol (ala FallenMusic.Modules.callback) ─────

    @handler(_cb, 1)
    async def on_callback(self, event):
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
        elif action == "pause":
            try:
                await (await self._call()).pause(chat_id)
                await self._answer(event, "sᴛʀᴇᴀᴍ ᴘᴀᴜsᴇᴅ 🥺")
            except Exception as e:
                await self._answer(event, f"❌ {e}", alert=True)
        elif action == "resume":
            try:
                await (await self._call()).resume(chat_id)
                await self._answer(event, "sᴛʀᴇᴀᴍ ʀᴇsᴜᴍᴇᴅ 💫")
            except Exception as e:
                await self._answer(event, f"❌ {e}", alert=True)

    @staticmethod
    async def _answer(event, text, alert=False):
        with contextlib.suppress(Exception):
            await event.answer(text, show_alert=alert)
