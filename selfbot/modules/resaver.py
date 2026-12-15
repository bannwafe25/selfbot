"""Restricted Saver — download media dari link t.me walaupun saving dimatikan.

.dl <link t.me>          → download media di pesan itu, kirim ke chat sekarang
.dl <link> <link> ...    → beberapa link sekaligus
Support: t.me/channel/123 (public) & t.me/c/1234567/123 (private).
"""
import asyncio
import os
import re
import tempfile

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler
from selfbot.module import Module

DL_PATTERN = re.compile(
    r"^\.?sdl\s+((?:https?://)?t\.me/[\s\S]+)$",
    re.IGNORECASE,
)

LINK_RE = re.compile(r"(?:https?://)?t\.me/(c/(\d+)|([A-Za-z0-9_]{4,}))/(\d+)", re.IGNORECASE)


class RestrictedSaver(Module):
    name = "Restricted Saver"
    cmds = ".sdl <link t.me>"
    desc = {
        "sdl": "Download media dari link t.me (saving dimatikan pun bisa)",
        "sdl multi": "Bisa beberapa link sekaligus dipisah spasi",
        "e.g.": ".sdl https://t.me/durov/141",
    }

    @staticmethod
    def _parse_links(text):
        out = []
        for m in LINK_RE.finditer(text or ""):
            if m.group(2):  # private: t.me/c/<internal_id>/<msg>
                out.append((int(f"-100{m.group(2)}"), int(m.group(4))))
            else:
                out.append((m.group(3), int(m.group(4))))
        return out

    @handler(filters.regex(DL_PATTERN), 1)
    async def on_message_out(self, event: Message) -> None:
        links = self._parse_links(self.message_text(event))
        if not links:
            return await event.edit_text("<b>Format:</b> <code>.sdl https://t.me/channel/123</code>")
        chat_id = event.chat.id
        await event.edit_text(f"<b>📥</b> Mengunduh {len(links)} pesan...")
        ok, fail = 0, []
        for chat, mid in links:
            try:
                msg = await self.client.app.get_messages(chat, mid)
                if not msg or (not msg.media and not (msg.text or msg.caption)):
                    fail.append(f"{mid}: kosong")
                    continue
                if not msg.media:
                    # teks aja — langsung salin
                    await self.client.app.send_message(chat_id, msg.text.markdown or msg.text.raw)
                    ok += 1
                    continue
                await self._send_media(chat_id, msg)
                ok += 1
            except Exception as e:
                fail.append(f"{mid}: {type(e).__name__}")
        text = f"<b>📥 Restricted Saver</b>\n‣ Berhasil: <b>{ok}</b>"
        if fail:
            text += f"\n‣ Gagal: {' • '.join(fail[:5])}"
        await event.edit_text(text)

    async def _send_media(self, chat_id, msg):
        media = (msg.photo or msg.video or msg.audio or msg.voice or msg.video_note
                 or msg.animation or msg.sticker or msg.document)
        cap = (msg.caption.markdown or "")[:1000] if msg.caption else ""
        with tempfile.TemporaryDirectory(dir="selfbot") as td:
            path = await self.client.app.download_media(msg, file_name=td + "/")
            if not path or not os.path.exists(path):
                raise RuntimeError("download kosong")
            size = os.path.getsize(path)
            ext = os.path.splitext(path)[1].lower()
            if msg.photo:
                if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                    await self.client.app.send_document(chat_id, path, caption=cap)
                else:
                    await self.client.app.send_photo(chat_id, path, caption=cap)
            elif msg.video:
                await self.client.app.send_video(chat_id, path, caption=cap,
                                                 supports_streaming=True)
            elif msg.voice:
                await self.client.app.send_voice(chat_id, path, caption=cap)
            elif msg.video_note:
                await self.client.app.send_video_note(chat_id, path)
            elif msg.animation:
                await self.client.app.send_animation(chat_id, path, caption=cap)
            elif msg.audio:
                await self.client.app.send_audio(chat_id, path, caption=cap,
                                                 title=msg.audio.title or None)
            else:
                await self.client.app.send_document(chat_id, path, caption=cap,
                                                    force_document=size > 20 * 1024 * 1024)
