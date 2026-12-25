import contextlib
import datetime
import random
import re

from pyrogram import enums, filters
from pyrogram.errors import RPCError
from pyrogram.types import Message

from selfbot import listener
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

    async def _collect(self, cmd: str, limit: int = 300) -> list:
        """file_id media dari channel sumber; di-cache biar gak search ulang."""
        if cached := self._cache.get(cmd):
            return cached
        src, flt = SOURCES[cmd]
        ids = []
        async for m in self.client.app.search_messages(src, filter=flt, limit=limit):
            if m.video or m.animation:
                ids.append(m.video.file_id if m.video else m.animation.file_id)
            elif m.photo:
                ids.append(m.photo.file_id)
        self._cache[cmd] = ids
        return ids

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

        kwargs = {"reply_to_message_id": event.id}
        with contextlib.suppress(Exception):
            await event.delete()
        try:
            if cmd == "ppcp":
                # Ambil 2 foto acak jadi couple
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
