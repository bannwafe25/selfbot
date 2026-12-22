"""Pemilik tunggal jalur rich message.

Semua modul kirim rich lewat sini — tidak ada lagi handler inline yang
dipasang di dalam modul. Tiga pola yang didukung:

1. ``rich_send(event, blocks)`` — kartu muncul sebagai balasan inline,
   command dihapus. Ini jalur default untuk hampir semua perintah.
   Tanpa event → balikin False (modul pakai fallback teks sendiri).
2. ``rich_send_to_chat(chat_id, blocks)`` — inline juga, tapi ke chat
   tertentu tanpa event (kartu autoplay/queue music). Fallback terakhir
   bot langsung via ``send_rich_blocks``.
3. ``rich_send_direct(chat_id, blocks)`` — dikirim langsung oleh bot
   (bukan inline), cuma buat kartu latar belakang/log (TTL Guard).

Sekaligus menangani inline query yang datang dari user (mis. ``help``).

Catatan Telegram: rich message hanya dirender untuk akun bot. Klien yang
mengirim hasil inline selalu akun user (``self.client.app``) karena bot
kena ``BOT_METHOD_INVALID``; yang menyusun rich-nya tetap bot.
"""

import contextlib
import datetime
import inspect
import logging
import os

from pyrogram.errors import RPCError
from pyrogram.filters import regex as _rx_regex
from pyrogram.handlers import CallbackQueryHandler, RawUpdateHandler
from pyrogram.raw import functions as rawfn
from pyrogram.raw.types import (
    InputBotInlineMessageRichMessage,
    InputBotInlineResult,
    InputPeerChannel,
    InputPeerChat,
    InputPeerUser,
    UpdateBotInlineQuery,
)

from selfbot import rp


class Rich:
    """Mixin: pengiriman rich + registry route inline query.

    Registry sengaja level class — satu bot, satu proses: semua modul menulis
    ke dict yang sama dan handler inline hanya dipasang sekali.
    """

    logger = logging.getLogger("Rich")
    _rich_routes: dict = {}
    _rich_ready: bool = False

    # ── handler inline (dipasang sekali per proses) ──────────────────
    def _rich_setup(self) -> None:
        if Rich._rich_ready:
            return

        bot = self.client.bot

        async def _on_query(_c, update, users, chats) -> None:
            if not isinstance(update, UpdateBotInlineQuery):
                return
            q = str(update.query)
            for token, builder in list(Rich._rich_routes.items()):
                if not q.startswith(token):
                    continue
                try:
                    rich = builder(q)
                    if inspect.isawaitable(rich):
                        rich = await rich
                    if rich is None:
                        return
                    raw = await rich.write(client=bot)
                    await bot.invoke(
                        rawfn.messages.SetInlineBotResults(
                            query_id=update.query_id,
                            results=[
                                InputBotInlineResult(
                                    id=str(update.query_id),
                                    type="article",
                                    title="Result",
                                    send_message=InputBotInlineMessageRichMessage(
                                        rich_message=raw
                                    ),
                                )
                            ],
                            cache_time=0,
                        )
                    )
                except Exception as e:
                    self.logger.warning(f"inline route {token}: {e!r}")
                return

        handler = RawUpdateHandler(_on_query)
        bot.add_handler(handler, group=-2)

        # Tombol Tutup global (callback_data b"0"): jawab + hapus kartu.
        # Dipasang sekali di sini biar semua modul yang naruh tombol
        # "Tutup" tanpa handler sendiri gak jadi tombol mati.
        async def _on_close(_c, cq) -> None:
            with contextlib.suppress(Exception):
                await cq.answer("Tutup")
            if getattr(cq, "inline_message_id", None):
                # kartu rich inline: message=None, hapus lewat inline id
                try:
                    from pyrogram.utils import unpack_inline_message_id

                    d = unpack_inline_message_id(cq.inline_message_id)
                    cid = getattr(d, "owner_id", None)
                    mid = getattr(d, "id", None)
                    if cid and mid:
                        with contextlib.suppress(Exception):
                            await self.client.app.delete_messages(cid, mid)
                except Exception as e:
                    self.logger.warning(f"close inline: {e!r}")
            elif getattr(cq, "message", None):
                with contextlib.suppress(Exception):
                    await cq.message.delete()

        close = CallbackQueryHandler(_on_close, _rx_regex(r"^0$"))
        bot.add_handler(close, group=99)
        app = self.client.app
        if app is not None:
            app.add_handler(CallbackQueryHandler(_on_close, _rx_regex(r"^0$")), group=99)
        Rich._rich_ready = True

    def rich_route(self, token: str, builder) -> None:
        """Daftarkan jawaban inline query. ``builder(query) -> InputRichMessage``."""
        self._rich_setup()
        Rich._rich_routes[token] = builder

    # ── jalur kirim ─────────────────────────────────────────────────
    async def _rich_send_raw(self, event, msg, token: str) -> bool:
        """Kirim InputRichMessage (belum di-write) sebagai balasan inline."""
        self._rich_setup()
        Rich._rich_routes[token] = lambda _q, _msg=msg: _msg

        bot = self.client.bot
        sender = event._client if event is not None else self.client.app
        try:
            res = await sender.get_inline_bot_results(bot.me.id, token)
        except RPCError as e:
            self.logger.warning(f"inline lookup {token}: {e!r}")
            return False
        finally:
            Rich._rich_routes.pop(token, None)

        if not res or not res.results:
            return False

        with contextlib.suppress(Exception):
            await event.reply_inline_bot_result(res.query_id, res.results[0].id)
            await event.delete()
        return True

    async def rich_send(self, event, blocks, prefix: str = "rich",
                        fallback_text: str | None = None) -> bool:
        """Kirim kartu rich sebagai balasan inline. False = pakai fallback."""
        if not blocks or event is None:
            return False
        try:
            msg = rp.blocks_message(*list(blocks))
            token = f"{prefix}{int(datetime.datetime.now().timestamp() * 1000)}"
            return await self._rich_send_raw(event, msg, token)
        except Exception as e:
            self.logger.warning(f"rich_send {prefix}: {e!r}")
            return False

    async def rich_send_to_chat(self, chat_id, blocks, prefix: str = "rich") -> bool:
        """Kartu rich via inline ke chat tertentu tanpa event (mis. kartu autoplay).

        Alur sama dengan rich_send, tapi pengiriman pakai messages
        .SendInlineBotResult langsung ke peer, bukan reply ke sebuah event.
        """
        if not blocks:
            return False
        try:
            msg = rp.blocks_message(*list(blocks))
            token = f"{prefix}{int(datetime.datetime.now().timestamp() * 1000)}"
            self._rich_setup()
            Rich._rich_routes[token] = lambda _q, _msg=msg: _msg

            bot = self.client.bot
            app = self.client.app
            try:
                res = await app.get_inline_bot_results(bot.me.id, token)
            except RPCError as e:
                self.logger.warning(f"inline lookup {token}: {e!r}")
                return False
            finally:
                Rich._rich_routes.pop(token, None)
            if not res or not res.results:
                return False

            peer = await app.resolve_peer(chat_id)
            if not isinstance(peer, (InputPeerChat, InputPeerUser, InputPeerChannel)):
                return False
            await app.invoke(rawfn.messages.SendInlineBotResult(
                peer=peer,
                random_id=int.from_bytes(os.urandom(8), "big", signed=True),
                query_id=res.query_id,
                id=res.results[0].id,
            ))
            return True
        except Exception as e:
            self.logger.warning(f"rich_send_to_chat {prefix}: {e!r}")
            return False

    async def rich_send_direct(self, chat_id, blocks, fallback_text: str | None = None,
                               delete=None) -> bool:
        """Kirim kartu rich langsung oleh bot (bukan inline)."""
        try:
            await self.client.bot.send_rich_message(
                chat_id, rp.blocks_message(*list(blocks)))
        except Exception as e:
            self.logger.warning(f"rich_send_direct: {e!r}")
            if fallback_text:
                with contextlib.suppress(Exception):
                    await self.client.bot.send_message(chat_id, fallback_text)
                    return True
            return False

        if delete is not None:
            with contextlib.suppress(Exception):
                await delete.delete()
        return True

    # ── jawab inline query langsung ─────────────────────────────────
    async def rich_answer_inline(self, event, blocks, title: str = "Result") -> bool:
        """Jawab InlineQuery dengan kartu rich (tanpa registry route)."""
        try:
            from pyrogram.raw.types import (
                InputBotInlineMessageRichMessage,
                InputBotInlineResult,
            )

            raw = await rp.blocks_message(*list(blocks)).write(client=self.client.bot)
            await self.client.bot.invoke(
                rawfn.messages.SetInlineBotResults(
                    query_id=int(event.id),
                    results=[
                        InputBotInlineResult(
                            id=str(event.id),
                            type="article",
                            title=title,
                            send_message=InputBotInlineMessageRichMessage(
                                rich_message=raw
                            ),
                        )
                    ],
                    cache_time=0,
                )
            )
            return True
        except Exception as e:
            self.logger.warning(f"rich_answer_inline {title}: {e!r}")
            return False

    # ── kompat: nama lama yang dipakai modul ─────────────────────────
    async def send_rich_blocks(self, event, blocks, query_prefix: str = "rich",
                               chat_id: int | None = None) -> bool:
        if event is None and chat_id:
            # tanpa event tetap inline (messages.SendInlineBotResult) —
            # bot langsung hanya fallback terakhir.
            sent = await self.rich_send_to_chat(chat_id, blocks, prefix=query_prefix)
            if sent:
                return True
            return await self.rich_send_direct(chat_id, blocks)
        return await self.rich_send(event, blocks, prefix=query_prefix)

    async def send_rich(self, event, title: str, rows: list, note: str = "",
                        query_prefix: str = "rich", buttons: list | None = None,
                        extra_blocks: list | None = None,
                        media_file: str | None = None,
                        media_type: str = "video") -> bool:
        """Kartu tabel: judul + tabel metrik + catatan + tombol.

        ``rows`` = [(label, nilai)], ``buttons`` = [(teks, callback_data, style)].
        """
        try:
            blocks = [rp.heading([rp.marked(rp.bold(title))], size=2)]

            if media_file:
                try:
                    from pyrogram.types import InputMediaPhoto, InputMediaVideo

                    media = (InputMediaPhoto(media_file) if media_type == "photo"
                             else InputMediaVideo(media_file))
                    blocks.append(
                        rp.photo_block(media) if media_type == "photo"
                        else rp.video_block(media)
                    )
                except Exception as e:
                    self.logger.warning(f"media block: {e!r}")

            if rows:
                trows = [[
                    rp.table_cell(rp.bold("Metrik"), is_header=True, align="left"),
                    rp.table_cell(rp.bold("Detail"), is_header=True, align="center"),
                ]]
                for k, v in rows:
                    trows.append([
                        rp.table_cell(str(k).strip(), align="left"),
                        rp.table_cell(str(v), align="center"),
                    ])
                blocks.append(rp.table(trows, bordered=True, striped=True, compact=False))

            blocks.extend(extra_blocks or [])
            if note:
                blocks.append(rp.expandable_quote(rp.italic(note)))

            btns = [rp.btn("Tutup", b"0", style=rp.Style.DANGER)]
            for btext, bdata, bstyle in (buttons or []):
                btns.append(rp.btn(btext, bdata, style=bstyle or rp.Style.PRIMARY))
            blocks.append(rp.buttons(*btns))

            return await self.rich_send(event, blocks, prefix=query_prefix)
        except Exception as e:
            self.logger.warning(f"send_rich {query_prefix}: {e!r}")
            return False


def ce(key: str, fallback: str):
    """Emoji biasa — custom emoji premium sudah dibuang."""
    return fallback
