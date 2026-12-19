"""Restricted Saver — download media dari link t.me walaupun saving dimatikan.

.dl <link t.me>          → download media di pesan itu, kirim ke chat sekarang
.dl <link> <link> ...    → beberapa link sekaligus
Support: t.me/channel/123 (public) & t.me/c/1234567/123 (private).
"""
import asyncio
import contextlib
import html
import os
import re
import tempfile

from pyrogram import filters
from pyrogram.types import CallbackQuery, Message

from selfbot.listener import handler
from selfbot.module import Module

DL_PATTERN = re.compile(
    r"^\.?sdl\s+((?:https?://)?t\.me/[\s\S]+)$",
    re.IGNORECASE,
)

LINK_RE = re.compile(r"(?:https?://)?t\.me/(c/(\d+)|([A-Za-z0-9_]{4,}))/(\d+)", re.IGNORECASE)


async def _cb(flt, event):
    if not isinstance(event, CallbackQuery):
        return False
    data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
    return data == "saver:close"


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
        resolved = {}
        for chat, mid in links:
            try:
                if chat not in resolved:
                    # resolve peer dulu biar gak kena CHANNEL_INVALID
                    ch = await self.client.app.get_chat(chat)
                    resolved[chat] = ch.id
                msg = await self.client.app.get_messages(resolved[chat], mid)
                if not msg or (not msg.media and not (msg.text or msg.caption)):
                    fail.append(f"{mid}: kosong")
                    continue
                if not msg.media:
                    # teks aja — langsung salin
                    await self.client.app.send_message(chat_id, msg.text.markdown or msg.text.raw)
                    ok += 1
                    continue
                # media di dalam kartu rich; gagal → kirim biasa
                if not await self._save_card(chat_id, event, msg):
                    await self._send_media(chat_id, msg)
                ok += 1
            except Exception as e:
                if "CHANNEL_INVALID" in type(e).__name__ or "ChannelInvalid" in str(type(e).__name__):
                    fail.append(f"{mid}: akun gak punya akses/belum join channel itu")
                else:
                    fail.append(f"{mid}: {type(e).__name__}")
        # pesan command dihapus — hasil udah ada di kartu-kartu rich
        if ok:
            with contextlib.suppress(Exception):
                await event.delete()
        if fail or not ok:
            text = f"<b>📥 Restricted Saver</b>\n‣ Berhasil: <b>{ok}</b>"
            if fail:
                text += f"\n‣ Gagal: {' • '.join(fail[:5])}"
            if ok:
                with contextlib.suppress(Exception):
                    await self.client.app.send_message(event.chat.id, text)
            else:
                with contextlib.suppress(Exception):
                    await event.edit_text(text)

    def _media_block(self, msg, path):
        """Blok richpyro sesuai jenis media, atau None (kirim biasa)."""
        import richpyro as rp
        if msg.photo:
            return rp.photo_block(rp.photo_media(path))
        if msg.video:
            v = msg.video
            return rp.video_block(rp.video_media(path, width=v.width or 0,
                                                height=v.height or 0,
                                                duration=v.duration or 0,
                                                supports_streaming=True))
        if msg.animation:
            a = msg.animation
            return rp.animation_block(rp.animation_media(path, width=a.width or 0,
                                                         height=a.height or 0,
                                                         duration=a.duration or 0))
        if msg.audio:
            a = msg.audio
            return rp.audio_block(rp.audio_media(path, duration=a.duration or 0,
                                                 performer=a.performer or None,
                                                 title=a.title or None))
        if msg.sticker or not (msg.voice or msg.video_note):
            return rp.document_block(rp.document_media(path))
        return None  # voice & video note: block tidak tersedia

    async def _save_card(self, chat_id, event, msg) -> bool:
        """Kartu rich ala scrapr: media block + divider + para + footer."""
        cap = (msg.caption.markdown or "")[:200] if msg.caption else ""
        with tempfile.TemporaryDirectory(dir="selfbot") as td:
            path = await self.client.app.download_media(msg, file_name=td + "/")
            if not path or not os.path.exists(path):
                return False
            try:
                import richpyro as rp
                from pyrogram.types import InputMediaPhoto, InputMediaVideo
                from selfbot.methods.format import ce

                jenis = ("Foto" if msg.photo else "Video" if msg.video else
                         "GIF" if msg.animation else "Audio" if msg.audio else
                         "Voice" if msg.voice else "Video Note" if msg.video_note else
                         "Stiker" if msg.sticker else "File")
                size_mb = os.path.getsize(path) / 1024 / 1024
                if msg.photo:
                    media = rp.photo_block(InputMediaPhoto(path))
                elif msg.video or msg.animation:
                    media = rp.video_block(InputMediaVideo(path))
                else:
                    media = None  # voice/vnote/sticker/file: kirim biasa
                info = [
                    ce("emo_sukses", "✅"), " ", rp.marked(rp.bold("Tersimpan")), "\n",
                    (cap or jenis)[:200], "\n",
                    f"{jenis} • {size_mb:.1f} MB",
                ]
                if media:
                    blocks = [media, rp.divider(), rp.para(info), rp.footer("@zpfuckappbot")]
                    rich_raw = await rp.blocks_message(*blocks).write(client=self.client.bot)
                    return await self._dispatch_rich(event, rich_raw, "saver")
                return False
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"rich media card gagal: {e!r}")
                return False

    @handler(_cb, 2)
    async def on_inline_callback(self, event) -> None:
        data = event.data.decode() if isinstance(event.data, bytes) else (event.data or "")
        if data != "saver:close":
            return
        if getattr(event, "message", None):
            await event.message.delete()
        elif getattr(event, "inline_message_id", None):
            cid, mid = self.ids(event.inline_message_id)
            await self.client.app.delete_messages(cid, mid)
        with contextlib.suppress(Exception):
            await event.answer()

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
