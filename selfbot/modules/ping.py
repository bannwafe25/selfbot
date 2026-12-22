import asyncio
import datetime
import re

from pyrogram import Client, filters
from pyrogram.raw.functions import Ping as Latency
from pyrogram.types import (
    CallbackQuery,
    ChosenInlineResult,
    InlineQuery,
    Message,
    Update,
)

from selfbot import rp
from selfbot.emo_prem import ce
from selfbot.listener import handler, reply
from selfbot.module import Module

pattern = re.compile(r"^p(?:ing)?$")


class Ping(Module):
    name = "Selfbot Latency"
    cmds = "p(ing)?"
    desc = {"?": "Optional", "e.g.": "ping"}

    @handler(filters.regex(pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        await self.execute(event)

    @handler(filters.regex(pattern), 2)
    async def on_inline_query(self, event: InlineQuery) -> None:
        pass  # dijawab lewat rich_route

    @handler(filters.regex(pattern), 3)
    async def on_inline_result(self, event: ChosenInlineResult) -> None:
        await self.execute(event)

    @handler(filters.regex(pattern), 4)
    async def on_inline_callback(self, event: CallbackQuery) -> None:
        await self.execute(event)

    async def ping(self, client: Client) -> str:
        now = datetime.datetime.now(datetime.UTC)
        await client.invoke(Latency(ping_id=0))
        return self.fmtsec(now, 1)

    async def _blocks(self) -> list:
        now, (app, bot) = (
            datetime.datetime.now(datetime.UTC),
            await asyncio.gather(self.ping(self.client.app), self.ping(self.client.bot)),
        )
        app_ms = re.sub(r"[^0-9.]", "", str(app)) or app
        bot_ms = re.sub(r"[^0-9.]", "", str(bot)) or bot
        wib = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7)))

        rows = [
            ("App", f"{app_ms} ms"),
            ("Bot", f"{bot_ms} ms"),
            ("Waktu Server", wib.strftime("%H:%M:%S WIB")),
        ]
        trows = [[
            rp.table_cell([ce("emo_net", "🔍"), " ", rp.bold("Metrik")],
                          is_header=True, align="left"),
            rp.table_cell([ce("emo_warn", "📢"), " ", rp.bold("Detail Hasil")],
                          is_header=True, align="center"),
        ]]
        for label, value in rows:
            trows.append([
                rp.table_cell(label, align="left"),
                rp.table_cell(value, align="center"),
            ])

        return [
            rp.heading([ce("emo_ping", "⚡"), " ", rp.marked(rp.bold("PING"))], size=2),
            rp.table(trows, bordered=True, striped=True, compact=False),
            rp.buttons(rp.btn([ce("emo_tutup", "❌")], callback_data=b"0",
                              style=rp.Style.DANGER)),
        ]

    async def execute(self, event: Update) -> None:
        if isinstance(event, Message) and getattr(event, "_from_rich", False):
            return
        if isinstance(event, Message):
            await self.respond(event, "<code>...</code>")
        else:
            await event.edit_message_reply_markup(
                self.ikm(("...", "user", event._client.me.id))
            )

        if isinstance(event, Message):
            if not await self.rich_send(event, await self._blocks(), prefix="ping"):
                await self.respond(
                    event,
                    self.fmtmsg("PING", {"App": self.fmtsec(0), "Bot": self.fmtsec(0)}),
                )
            return

        await self.rich_send(event, await self._blocks(), prefix="ping")
