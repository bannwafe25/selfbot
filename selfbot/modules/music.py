"""Music module — ringkas. Engine Sparrow API (apisparrow.site).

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
from selfbot.methods.format import ce
from selfbot.module import Module

MUSIC_PATTERN = re.compile(r"^(?:play|vplay|skip|stop|end)(?:\s+([\s\S]+))?$", re.IGNORECASE)
SPARROW = "https://apisparrow.site"


def _cb(flt, event):
    if not isinstance(event, CallbackQuery):
        return False
    data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
    return bool(re.match(r"^music:(skip|stop|close|qclose|playnow:\d+)$", data))


def _search(query):
    """YouTube search via yt-dlp → (vid, title, author)."""
    import yt_dlp

    opts = {"quiet": True, "default_search": "ytsearch1",
            "skip_download": True, "extract_flat": True}
    with yt_dlp.YoutubeDL(opts) as y:
        data = y.extract_info(f"ytsearch1:{query}", download=False)
    entries = data.get("entries") or []
    if not entries:
        return None
    e = entries[0]
    return e.get("id"), e.get("title", "?"), e.get("uploader") or e.get("channel") or "-"


def _download(vid, dest, video):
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
        "play <judul>": "Assistant join VC & putar audio.",
        "vplay <judul>": "Putar video di VC.",
        "skip": "Lewati lagu.",
        "stop": "Stop & keluar VC.",
        "e.g.": "play melukis senja",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.call = None
        self.chat = None          # chat_id VC aktif
        self.queues = {}          # chat_id -> [info, ...] (index 0 = now playing)
        self.np_msgs = {}         # chat_id -> Message kartu

    # ── pytgcalls ──────────────────────────────────────────────

    async def _call(self):
        if self.call is None:
            from pytgcalls import PyTgCalls
            from pytgcalls import types as pt

            self.call = PyTgCalls(self.client.assistant)

            @self.call.on_update()
            async def _on_update(_, update):
                if isinstance(update, pt.StreamEnded):
                    await self._next(update.chat_id, announce=False)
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

    async def _next(self, chat_id, announce=True):
        q = self.queues.get(chat_id) or []
        if q:
            head = q.pop(0)
            self._rm(head.get("dest"))
        if q and q[0].get("dest"):
            await self._play(None, chat_id, q[0])   # prefetch siap → instan
        elif q:
            await self._play(None, chat_id, q[0])
        else:
            await self._leave(chat_id, "🎵 <b>Queue habis</b> — assistant keluar VC.")

    async def _leave(self, chat_id, text=None):
        with contextlib.suppress(Exception):
            if self.call:
                await self.call.leave_call(chat_id)
        for it in self.queues.pop(chat_id, []):
            self._rm(it.get("dest"))
        if self.chat == chat_id:
            self.chat = None
        await self._del_card(chat_id)
        if text:
            with contextlib.suppress(Exception):
                await self.client.app.send_message(chat_id, text)

    @staticmethod
    def _rm(dest):
        if dest:
            with contextlib.suppress(Exception):
                d = os.path.dirname(dest)
                shutil.rmtree(d, ignore_errors=True) if "music_" in os.path.basename(d) else os.remove(dest)

    # ── playback ───────────────────────────────────────────────

    async def _play(self, event, chat_id, info):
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
                        await self._play(None, chat_id, q[0])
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
        if len(q) > 1 and not q[1].get("dest"):        # prefetch lagu berikutnya
            asyncio.ensure_future(self._prefetch(q[1]))

    async def _prefetch(self, info):
        with contextlib.suppress(Exception):
            tmp = tempfile.mkdtemp(prefix="music_")
            dest = os.path.join(tmp, info["vid"].replace(":", "_") + ".m4a")
            await asyncio.to_thread(_download, info["vid"], dest, False)
            info["dest"] = dest
            self.logger.info(f"music: prefetch OK ({info['title'][:40]})")

    # ── kartu ──────────────────────────────────────────────────

    async def _card(self, chat_id, info, event):
        await self._del_card(chat_id)
        q = self.queues.get(chat_id) or []
        pos = f" • antrian: {len(q) - 1}" if len(q) > 1 else ""
        done = False
        try:
            import richpyro as rp
            from pyrogram.enums import ButtonStyle as BS

            blocks = [
                rp.heading([ce("emo_now", "🎙"), " ", rp.bold("Now Playing")], size=2),
                rp.para([rp.bold(info["title"])]),
                rp.para([f"👤 {info['author']}  •  {'Video' if info['video'] else 'Audio'}{pos}"]),
                rp.buttons(
                    rp.btn("⏭", callback_data=b"music:skip", style=BS.SUCCESS),
                    rp.btn("⏹", callback_data=b"music:stop", style=BS.DANGER),
                    rp.btn([ce("emo_tutup", "❌")], callback_data=b"music:close", style=BS.DANGER),
                ),
            ]
            done = await self.send_rich_blocks(event, blocks, query_prefix="music", chat_id=chat_id)
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"rich card gagal: {e!r}")
        if not done:
            text = (f"<b>🎵 Now Playing</b>\n<blockquote><b>{info['title']}</b>\n"
                    f"👤 {info['author']}  •  {'Video' if info['video'] else 'Audio'}{pos}</blockquote>")
            kb = IKM([[
                IKB("⏭", callback_data="music:skip"),
                IKB("⏹", callback_data="music:stop"),
                IKB("❌", callback_data="music:close"),
            ]])
            try:
                sent = await self.client.app.send_message(chat_id, text, reply_markup=kb)
                self.np_msgs[chat_id] = sent
            except Exception as e:
                self.logger.warning(f"card gagal: {e!r}")
        if event is not None:
            with contextlib.suppress(Exception):
                await event.delete()

    async def _del_card(self, chat_id):
        msg = self.np_msgs.pop(chat_id, None)
        if msg:
            with contextlib.suppress(Exception):
                await self.client.app.delete_messages(chat_id, [msg.id], revoke=True)

    async def _status(self, event, text):
        if event is None:
            return
        with contextlib.suppress(Exception):
            await event.reply(text)

    # ── handler ────────────────────────────────────────────────

    @handler(filters.regex(MUSIC_PATTERN), 1)
    async def on_message_out(self, event: Message):
        action = self.message_text(event).strip().split()[0].lower()
        m = MUSIC_PATTERN.match(self.message_text(event).strip())
        query = (m.group(1) or "").strip() if m else ""
        try:
            chat_id = event.chat.id
        except Exception:
            return
        if action == "skip":
            return await self._next(chat_id, announce=False)
        if action in ("stop", "end"):
            return await self._leave(chat_id, "⏹ <b>Stopped</b> — assistant keluar VC.")
        # play / vplay
        if not query:
            return await self._status(event, f"<b>Usage:</b> <code>{action} &lt;judul&gt;</code>")
        await self._status(event, f"🔍 Mencari: <b>{query}</b> ...")
        try:
            res = await asyncio.to_thread(_search, query)
            if not res:
                return await self._status(event, "❌ Lagu tidak ditemukan.")
        except Exception as e:
            return await self._status(event, f"❌ Search gagal: <code>{e}</code>")
        vid, title, author = res
        info = {"vid": vid, "title": title, "author": author,
                "video": action == "vplay", "dest": None}
        q = self.queues.setdefault(chat_id, [])
        if self.chat == chat_id and q:
            q.append(info)
            await self._status(event, f"➕ <b>Masuk Antrian #{len(q)}</b> — {title}")
            return
        q.insert(0, info)
        await self._play(event, chat_id, info)

    @handler(_cb, 1)
    async def on_callback(self, event):
        data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
        action = data.split(":", 1)[1]
        chat_id = self.chat
        if action == "qclose":
            with contextlib.suppress(Exception):
                await event.answer()
            with contextlib.suppress(Exception):
                await event.message.delete()
            return
        if action.startswith("playnow:"):
            with contextlib.suppress(Exception):
                await event.answer()
            return
        if chat_id is None:
            return await self._answer(event, "Gak ada lagu yang diputar.")
        if action == "close":
            with contextlib.suppress(Exception):
                await event.answer()
            with contextlib.suppress(Exception):
                await event.message.delete()
        elif action == "skip":
            await self._answer(event, "⏭ Skip...")
            await self._next(chat_id, announce=False)
        elif action == "stop":
            await self._answer(event, "⏹ Stop...")
            await self._leave(chat_id, "⏹ <b>Stopped</b> — assistant keluar VC.")

    @staticmethod
    async def _answer(event, text):
        with contextlib.suppress(Exception):
            await event.answer(text, show_alert=False)
