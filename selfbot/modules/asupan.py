import contextlib
import datetime
import random
import re

from pyrogram import enums, filters
from pyrogram.errors import RPCError
from pyrogram.types import CallbackQuery, Message

from selfbot import listener
from selfbot import rp
from selfbot.module import Module

pattern = re.compile(r"^(asupan|cewek|cowok|pap|ppcp)$")

# Sumber media (channel publik) + tipe konten per command
SOURCES = {
    "asupan": ("@AsupanNyaSaiki", enums.MessagesFilter.VIDEO),
    "cewek": ("@AyangSaiki", enums.MessagesFilter.PHOTO),
    "cowok": ("@Ayang2Saiki", enums.MessagesFilter.PHOTO),
    "pap": ("@mm_kyran", enums.MessagesFilter.PHOTO),
    "ppcp": ("@medialuci", enums.MessagesFilter.PHOTO),
}


class Asupan(Module):
    name = "Asupan"
    cmds = "asupan|cewek|cowok|pap|ppcp"
    desc = {
        "asupan": "Video random",
        "cewek": "Foto cewek random",
        "cowok": "Foto cowok random",
        "pap": "Pap random",
        "ppcp": "Foto couple (2 foto)",
    }

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._cache: dict[str, list] = {}
        self._meta: dict[str, dict] = {}

    async def _collect(self, cmd: str, limit: int = 300) -> list:
        """file_id media dari channel sumber; di-cache biar gak search ulang."""
        if cached := self._cache.get(cmd):
            return cached
        src, flt = SOURCES[cmd]
        ids = []
        async for m in self.client.app.search_messages(src, filter=flt, limit=limit):
            if m.video or m.animation:
                fid = m.video.file_id if m.video else m.animation.file_id
                ids.append(fid)
                self._meta[fid] = {
                    "width": m.video.width or 0,
                    "height": m.video.height or 0,
                    "duration": m.video.duration or 0,
                }
            elif m.photo:
                ids.append(m.photo.file_id)
        self._cache[cmd] = ids
        return ids

    @listener.handler(filters.regex(re.compile(r"^asupan/next/(asupan|cewek|cowok|pap|ppcp)$")), 4)
    async def on_inline_callback(self, event: CallbackQuery) -> None:
        """Tombol Lagi — rebuild kartu dengan media baru, edit inline."""
        (cmd,) = event.matches[0].groups()
        await event.answer("Loading...")
        try:
            ids = await self._collect(cmd)
            if not ids:
                await event.answer("Sumber kosong.", show_alert=True)
                return

            from pyrogram.enums import ButtonStyle
            from pyrogram.raw import functions as rawfn
            from pyrogram.types import (
                InputMediaPhoto, InputMediaVideo,
            )
            from pyrogram.utils import unpack_inline_message_id

            import os
            import tempfile

            media = random.choice(ids)
            blocks = []
            with tempfile.TemporaryDirectory(dir="selfbot") as td:
                path = await self.client.app.download_media(media, file_name=td + "/")
                if not path or not os.path.exists(path):
                    raise RuntimeError("download gagal")
                if cmd == "asupan":
                    v = self._meta.get(media, {})
                    blocks.append(rp.video_block(InputMediaVideo(
                        path, width=v.get("width", 0), height=v.get("height", 0),
                        duration=v.get("duration", 0), supports_streaming=True,
                    )))
                else:
                    blocks.append(rp.photo_block(InputMediaPhoto(path)))
                if cmd == "ppcp":
                    p2 = await self.client.app.download_media(
                        random.choice([i for i in ids if i != media]),
                        file_name=td + "/",
                    )
                    blocks.insert(0, rp.photo_block(InputMediaPhoto(p2)))
                blocks += [
                    rp.heading([rp.marked(rp.bold(self.name))], size=2),
                    rp.para(rp.italic(self.desc.get(cmd, ""))),
                    rp.buttons(
                        rp.btn("Lagi", callback_data=f"asupan/next/{cmd}".encode(),
                               style=ButtonStyle.SUCCESS),
                        rp.btn("Tutup", callback_data=b"0", style=ButtonStyle.DANGER),
                        align="center",
                    ),
                ]
                # write DI DALAM with — upload butuh file temp masih ada
                raw = await rp.message(*blocks).write(
                    client=self.client.bot, chat_id=self.client.bot.me.id
                )
                await self.client.bot.invoke(
                    rawfn.messages.EditInlineBotMessage(
                        id=unpack_inline_message_id(event.inline_message_id),
                        rich_message=raw,
                    )
                )
        except Exception as e:
            self.logger.warning(f"asupan lagu callback: {e!r}")

    @listener.handler(filters.regex(pattern) & ~listener.reply, 1)
    async def on_message_out(self, event: Message) -> None:
        await event.edit_text("<code>...</code>")
        now = datetime.datetime.now(datetime.UTC)
        cmd = pattern.match(event.text).group(1)

        try:
            ids = await self._collect(cmd)
        except RPCError as e:
            await event.edit_text(
                self.fmtmsg(e.__class__.__name__,
                            e.MESSAGE.format(value=e.value), self.fmtsec(now))
            )
            return

        if not ids:
            await event.edit_text(
                self.fmtmsg("Kosong", "Sumber gak punya media / tidak terpakai",
                            self.fmtsec(now))
            )
            return

        # ── Rich card: download file ke temp dulu (file_id akun gak
        # bisa dipakai bot di inline — RICH_MESSAGE_*_INVALID), pola resaver
        try:
            import os
            import tempfile

            from selfbot import rp
            from pyrogram.enums import ButtonStyle
            from pyrogram.types import (
                InputMediaPhoto, InputMediaVideo,
            )

            def _block(path):
                if cmd == "asupan":
                    v = self._meta.get(path, {})
                    return rp.video_block(InputMediaVideo(
                        path, width=v.get("width", 0), height=v.get("height", 0),
                        duration=v.get("duration", 0), supports_streaming=True,
                    ))
                return rp.photo_block(InputMediaPhoto(path))

            media = random.choice(ids)
            blocks = []
            with tempfile.TemporaryDirectory(dir="selfbot") as td:
                path = await self.client.app.download_media(media, file_name=td + "/")
                if not path or not os.path.exists(path):
                    raise RuntimeError("download gagal")
                blocks.append(_block(path))
                if cmd == "ppcp":
                    p2 = await self.client.app.download_media(
                        random.choice([i for i in ids if i != media]),
                        file_name=td + "/",
                    )
                    blocks.insert(0, rp.photo_block(InputMediaPhoto(p2)))
                blocks += [
                    rp.heading([rp.marked(rp.bold(self.name))], size=2),
                    rp.para(rp.italic(self.desc.get(cmd, ""))),
                    rp.buttons(
                        rp.btn("Lagi", callback_data=f"asupan/next/{cmd}".encode(),
                               style=ButtonStyle.SUCCESS),
                        rp.btn("Tutup", callback_data=b"0", style=ButtonStyle.DANGER),
                        align="center",
                    ),
                ]
                if await self.rich_send(event, blocks, prefix="asupan"):
                    return
        except Exception as e:
            self.logger.warning(f"asupan rich: {e!r}")

        # ── Fallback: kirim media polos ──
        with contextlib.suppress(Exception):
            await event.delete()
        kwargs = {"reply_to_message_id": event.id}
        try:
            if cmd == "ppcp":
                pair = random.sample(ids, 2)
                await self.client.app.send_media_group(
                    event.chat.id,
                    media=[
                        __import__("pyrogram").types.InputMediaPhoto(p)
                        for p in pair
                    ],
                )
            elif cmd == "asupan":
                await self.client.app.send_video(
                    event.chat.id, random.choice(ids), **kwargs
                )
            else:
                await self.client.app.send_photo(
                    event.chat.id, random.choice(ids), **kwargs
                )
        except RPCError as e:
            await self.client.app.send_message(
                event.chat.id,
                self.fmtmsg(
                    e.__class__.__name__,
                    e.MESSAGE.format(value=e.value),
                    self.fmtsec(now),
                ),
            )
