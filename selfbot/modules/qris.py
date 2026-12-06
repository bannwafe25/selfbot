import contextlib
import os
import re

from pyrogram import filters
from pyrogram.errors import RPCError
from pyrogram.types import InlineQuery, Message

from selfbot.listener import handler, reply

from selfbot.methods.format import ce
from selfbot.module import Module

pattern = re.compile(r"^(?:qris|trakteer|sawer)(?:\s+(-d|--doc))?$", re.IGNORECASE)

ASSET = os.path.join(os.path.dirname(__file__), "..", "assets", "qris.png")
QRIS_URL = "https://zpkece.cloud/static/qris.png"


class Qris(Module):
    """Kirim poster QRIS pembayaran kedai zp."""

    name = "QRIS Payment"
    cmds = "qris (-d)?"
    desc = {
        "?": "-d kirim sebagai dokumen",
        "e.g.": "qris",
    }

    @handler(filters.regex(pattern) & ~reply, 0)
    async def on_message_out(self, event: Message) -> None:
        await self.execute(event)

    @handler(filters.regex(pattern), 1)
    async def on_message_in(self, event: Message) -> None:
        await self.execute(event)

    async def on_inline_query(self, event: InlineQuery) -> None:
        """Inline .qris → kartu rich: foto QRIS (URL) + tabel + Tutup."""
        if not os.path.isfile(ASSET):
            await event.answer([], cache_time=0)
            return
        try:
            bot = self.client.bot
            from pyrogram.enums import ButtonStyle
            from pyrogram.raw import functions as rawfn
            from pyrogram.raw.types import (
                InputBotInlineMessageRichMessage,
                InputBotInlineResult,
            )
            from pyrogram.types import (
                InputMediaPhoto,
                InputRichBlockButtons,
                InputRichBlockHeading,
                InputRichBlockPhoto,
                InputRichBlockTable,
                InputRichTableCell,
                InputRichMessage,
                RichMessageButton,
                RichTableColumn,
                RichTextBold,
            )
            import richpyro as rp

            heading = InputRichBlockHeading(
                rp.bold(f" {ce('emo_klip', '💳')} QRIS Payment"), size=1
            )
            table = InputRichBlockTable(
                header=[InputRichTableCell(content=RichTextBold("📋 Info"),
                                          column=RichTableColumn(width=30)),
                        InputRichTableCell(content=RichTextBold("📖 Detail"),
                                           column=RichTableColumn(width=70))],
                rows=[[
                    InputRichTableCell(content=ce("emo_profil", "👤 Tujuan")),
                    InputRichTableCell(content="kedai zp"),
                ], [
                    InputRichTableCell(content=ce("emo_klip", "💳 Metode")),
                    InputRichTableCell(content="QRIS — semua bank & e-wallet"),
                ], [
                    InputRichTableCell(content=ce("emo_net", "🌐 Cara bayar")),
                    InputRichTableCell(content="Scan → nominal → konfirmasi"),
                ], [
                    InputRichTableCell(content=ce("emo_proses", "⏱ Konfirmasi")),
                    InputRichTableCell(content="Kirim bukti transfer ke owner"),
                ]],
            )
            photo = InputRichBlockPhoto(photo=InputMediaPhoto(QRIS_URL))
            buttons = InputRichBlockButtons([
                RichMessageButton(text=RichTextBold(" Tutup"),
                                  style=ButtonStyle.DANGER,
                                  callback_data=b"0"),
            ])
            rich = InputRichMessage(
                blocks=[photo, heading, table, buttons]
            )
            rich_raw = await rich.write(client=bot, chat_id=bot.me.id)
            try:
                await bot.invoke(
                    rawfn.messages.SetInlineBotResults(
                        query_id=int(event.id),
                        results=[InputBotInlineResult(
                            id=str(event.id),
                            type="article",
                            title="QRIS Payment — kedai zp",
                            send_message=InputBotInlineMessageRichMessage(
                                rich_message=rich_raw,
                            ),
                        )],
                        cache_time=0,
                    ),
                )
            except RPCError as e:
                if "QUERY_ID_INVALID" in str(e):
                    self.logger.info("qris inline query expired — skipped")
                    return
                self.logger.warning(f"qris inline set error: {e!r}")
                await event.answer([], cache_time=0)
        except Exception:
            import traceback
            self.logger.warning(
                f"qris inline error:\n{traceback.format_exc()}"
            )
            with contextlib.suppress(Exception):
                await event.answer([], cache_time=0)

    async def execute(self, event: Message) -> None:
        m = pattern.match(event.text or "")
        as_doc = bool(m and m.group(1))
        if not os.path.isfile(ASSET):
            await self.respond(event, "<code>File QRIS gak ketemu.</code>")
            return
        with contextlib.suppress(Exception):
            await event.delete()

        if as_doc:
            await self.client.app.send_document(
                event.chat.id, ASSET,
                caption=" <b>QRIS kedai zp</b> — satu QRIS untuk semua",
            )
            return

        # Foto QRIS via bot + kartu rich di bawahnya (pola NP music)
        chat_id = event.chat.id
        with contextlib.suppress(Exception):
            await self.client.bot.send_photo(
                chat_id, ASSET,
                caption=" <b>QRIS kedai zp</b> — satu QRIS untuk semua",
            )
        rows = [
            (ce("emo_profil", "👤"), "Tujuan", "kedai zp"),
            (ce("emo_klip", "💳"), "Metode", "QRIS — semua bank & e-wallet"),
            (ce("emo_net", "🌐"), "Cara bayar", "Scan → nominal → konfirmasi"),
            (ce("emo_proses", "⏱"), "Konfirmasi", "Kirim bukti transfer ke owner"),
        ]
        await self.send_rich(event, "QRIS Payment", rows, query_prefix="qris")
