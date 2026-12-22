"""Dispatch pesan rich + custom emoji premium untuk SELFBOT via inline bot.

Custom emoji premium cuma render kalau sender-nya bot + inline result dipilih
oleh user. Pola (terbukti di starbot, diporting ke sini):
  userbot build blok rich -> bot jawab inline query dgn
  InputBotInlineMessageRichMessage -> userbot kirim sebagai inline result.

Pemakaian di module:
    from selfbot.richsend import rich_dispatch
    from selfbot import rp
    from pyrogram.types import InputRichMessage

    bot = self.client.bot
    rich_dispatch.ensure_handler(bot)
    blocks = [rp.heading([emo_prem("emo_robot", "🤖"), " ", rp.bold("PING")], size=1), ...]
    ok = await rich_dispatch.send_via_inline(event, blocks, query_prefix="myping")

Batasan Telegram (terverifikasi di starbot):
  - rp.expandable_quote & rp.mention(@username) -> RICH_MESSAGE_RICH_TEXT_INVALID
  - pesan inline gak bisa dihapus bot -> pakai tombol Tutup (callback b"0")
"""

import asyncio
import datetime as _dt
import logging

from selfbot.emo_prem import CUSTOM_EMOJI_IDS


def emo_prem(key: str, fallback: str):
    """RichText custom emoji premium dgn fallback emoji standar."""
    from selfbot import rp

    doc_id = CUSTOM_EMOJI_IDS.get(key)
    if doc_id:
        try:
            return rp.custom_emoji(str(doc_id), fallback)
        except Exception:
            return fallback
    return fallback


class _RichDispatch:
    def __init__(self):
        self.routes = {}
        self._handler_ready = False
        self.bot = None

    def ensure_handler(self, bot):
        """Pasang RAW handler di bot (sekali saja, shared antar module)."""
        if self._handler_ready:
            return
        from pyrogram.handlers import RawUpdateHandler
        from pyrogram.raw import functions as rawfn
        from pyrogram.raw.types import (
            InputBotInlineMessageRichMessage,
            InputBotInlineResult,
            UpdateBotInlineQuery,
        )

        self.bot = bot

        async def _answer(_c, update, users, chats):
            if not isinstance(update, UpdateBotInlineQuery):
                return
            q = str(update.query)
            for prefix, payload in list(self.routes.items()):
                if q.startswith(prefix):
                    rich_raw, markup = payload
                    try:
                        await bot.invoke(
                            rawfn.messages.SetInlineBotResults(
                                query_id=update.query_id,
                                results=[
                                    InputBotInlineResult(
                                        id=str(update.query_id),
                                        type="article",
                                        title="Result",
                                        send_message=InputBotInlineMessageRichMessage(
                                            rich_message=rich_raw,
                                            reply_markup=markup,
                                        ),
                                    )
                                ],
                                cache_time=0,
                            ),
                        )
                    except Exception as exc:
                        logging.getLogger(__name__).warning(f"[richsend] dispatch {prefix} failed: {exc!r}")
                    return

        handler = RawUpdateHandler(_answer)
        disp = bot.dispatcher
        if -2 not in disp.groups:
            disp.groups[-2] = []
            disp.groups = dict(sorted(disp.groups.items()))
        disp.groups[-2].append(handler)
        self._handler_ready = True

    async def send_via_inline(self, message, blocks, query_prefix="rich", markup=None):
        """Kirim pesan rich via inline bot, balas di posisi message, hapus command."""
        from pyrogram.types import InputRichMessage

        bot = self.bot
        rich_raw = await InputRichMessage(blocks=list(blocks)).write(client=bot)
        self.routes[query_prefix] = (rich_raw, markup)
        now = _dt.datetime.now(_dt.UTC)
        res = await message._client.get_inline_bot_results(
            bot.me.id, f"{query_prefix}{now.timestamp()}"
        )
        if not res.results:
            return False
        await asyncio.gather(
            message.reply_inline_bot_result(res.query_id, res.results[0].id),
            message.delete(),
        )
        return True


rich_dispatch = _RichDispatch()
