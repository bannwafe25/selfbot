import asyncio
import contextlib

from pyrogram.errors import RPCError
import datetime
import html
import logging
import sys
import traceback


class Format:
    logger = logging.getLogger("Format")

    def _ensure_rich_handler(self, ping_mod, rawfn, IMRichMsg, IBIR):
        """Pasang handler bersama group -2 di modul Ping (sekali saja)."""
        if getattr(ping_mod, "_rich_handler", None) is not None:
            return
        from pyrogram.raw.types import UpdateBotInlineQuery as _UBIQ
        from pyrogram.handlers import RawUpdateHandler

        bot = self.client.bot

        async def _shared_answer(_c, update, users, chats):
            if not isinstance(update, _UBIQ):
                return
            q = str(update.query)
            for mod, payload in getattr(ping_mod, "_rich_route", {}).items():
                if q.startswith(mod):
                    p_rich, p_close = payload
                    try:
                        await bot.invoke(
                            rawfn.messages.SetInlineBotResults(
                                query_id=update.query_id,
                                results=[
                                    IBIR(
                                        id=str(update.query_id),
                                        type="article",
                                        title="Result",
                                        send_message=IMRichMsg(
                                            rich_message=p_rich,
                                            reply_markup=p_close,
                                        ),
                                    )
                                ],
                                cache_time=0,
                            ),
                        )
                    except Exception as exc:
                        self.logger.warning(f"shared rich {mod} failed: {exc!r}")
                    return

        ping_mod._rich_route = getattr(ping_mod, "_rich_route", None) or {}
        ping_mod._rich_handler = RawUpdateHandler(_shared_answer)
        disp = bot.dispatcher
        if -2 not in disp.groups:
            disp.groups[-2] = []
            disp.groups = dict(sorted(disp.groups.items()))
        disp.groups[-2].append(ping_mod._rich_handler)

    async def send_rich_blocks(
        self,
        event,
        blocks: list,
        query_prefix: str = "rich",
        chat_id: int | None = None,
    ) -> bool:
        """Kirim rich message dari blok bebas (tanpa tabel wajib).

        blocks = list of richpyro blocks (para, details, photo_block, buttons, ...).
        Tombol Tutup otomatis ditambah kalau belum ada blok buttons.
        event=None (auto-next): kirim pesan rich baru ke chat VC aktif.
        Return True kalau sukses, False kalau perlu fallback HTML.
        """
        import datetime as _dt

        try:
            bot = self.client.bot
            from pyrogram.raw import functions as rawfn
            from pyrogram.raw.types import (
                InputBotInlineMessageRichMessage,
                InputBotInlineResult,
            )
            import richpyro as rp
            from pyrogram.enums import ButtonStyle
            from pyrogram.types import InputRichBlockButtons

            bl = list(blocks)
            # Tambah tombol Close kalau belum ada blok tombol
            if not any(isinstance(b, InputRichBlockButtons) for b in bl):
                bl.append(
                    rp.buttons(
                        rp.btn("Tutup", callback_data=b"0", style=ButtonStyle.DANGER)
                    )
                )

            rich_raw = await rp.blocks_message(*bl).write(client=bot)

            ping_mod = None
            try:
                ping_mod = self.client.modules.get("Ping")
            except Exception:
                pass
            if ping_mod is None:
                return False

            self._ensure_rich_handler(
                ping_mod, rawfn, InputBotInlineMessageRichMessage, InputBotInlineResult
            )
            if getattr(ping_mod, "_rich_route", None) is None:
                ping_mod._rich_route = {}
            ping_mod._rich_route[query_prefix] = (rich_raw, None)

            now = _dt.datetime.now(_dt.UTC)
            # Selalu pakai USERBOT untuk inline (bot kena BOT_METHOD_INVALID)
            _c = self.client.app

            try:
                res = await _c.get_inline_bot_results(
                    bot.me.id, f"{query_prefix}{now.timestamp()}"
                )
            except RPCError:
                _c = self.client.app
                res = await _c.get_inline_bot_results(
                    bot.me.id, f"{query_prefix}{now.timestamp()}"
                )
            if not res or not res.results:
                return False

            if event is None:
                # auto-next: kirim sebagai pesan baru via userbot ke chat VC
                if not chat_id:
                    return False
                msg = await _c.send_inline_bot_result(
                    chat_id, res.query_id, res.results[0].id,
                )
                try:
                    if msg and query_prefix == "music":
                        self.client.modules.get("Music").np_msg = msg
                except Exception:
                    pass
                return True

            # Reply via userbot ke chat event (bukan event.reply yang mungkin bot)
            _chat_id = event.chat.id if getattr(event, "chat", None) else chat_id
            if not _chat_id:
                return False
            msg = await _c.send_inline_bot_result(
                _chat_id, res.query_id, res.results[0].id,
            )
            try:
                if msg and query_prefix == "music":
                    self.client.modules.get("Music").np_msg = msg
            except Exception:
                pass
            return True
        except Exception as e:
            with contextlib.suppress(Exception):
                self.logger.warning(f"send_rich_blocks failed: {e!r}")
            return False

    async def _dispatch_rich(
        self,
        event,
        rich_raw,
        query_prefix: str = "rich",
    ) -> bool:
        """Register payload rich ke handler bersama (Ping) + kirim via inline bot.
        Return True kalau sukses terkirim, False kalau perlu fallback HTML."""
        import datetime as _dt

        bot = self.client.bot
        from pyrogram.raw import functions as rawfn
        from pyrogram.raw.types import (
            InputBotInlineMessageRichMessage,
            InputBotInlineResult,
        )

        ping_mod = None
        try:
            ping_mod = self.client.modules.get("Ping")
        except Exception:
            pass
        if ping_mod is None:
            return False
        self._ensure_rich_handler(ping_mod, rawfn, InputBotInlineMessageRichMessage, InputBotInlineResult)
        if getattr(ping_mod, "_rich_route", None) is None:
            ping_mod._rich_route = {}
        ping_mod._rich_route[query_prefix] = (rich_raw, None)

        now = _dt.datetime.now(_dt.UTC)
        _c = event._client if event is not None else self.client.app
        res = await _c.get_inline_bot_results(
            bot.me.id, f"{query_prefix}{now.timestamp()}"
        )
        if res.results:
            await asyncio.gather(
                event.reply_inline_bot_result(res.query_id, res.results[0].id),
                event.delete(),
            )
            return True
        return False

    async def send_rich(
        self,
        event,
        title: str,
        rows: list,
        note: str = "",
        query_prefix: str = "rich",
        buttons: list | None = None,
        extra_blocks: list | None = None,
        media_file: str | None = None,
        media_type: str = "video",
    ) -> bool:
        """Kirim rich table via inline bot. rows = [(param, keterangan), ...].
        buttons = [(teks, callback_data, ButtonStyle|None), ...].
        Return True kalau sukses terkirim, False kalau perlu fallback HTML."""
        try:
            bot = self.client.bot
            import richpyro as rp
            from pyrogram.enums import ButtonStyle

            # Panel card: tabel mini judul + divider + tabel isi + catatan + tombol
            from selfbot.emo_prem import CUSTOM_EMOJI_IDS

            def _ce(key, fallback):
                cid = CUSTOM_EMOJI_IDS.get(key)
                return rp.custom_emoji(str(cid), fallback) if cid else fallback

            trows = [[rp.table_cell([_ce("emo_speed", "📊"), " ", rp.bold("Metrik")], is_header=True, align="left"),
                      rp.table_cell([_ce("emo_net", "📢"), " ", rp.bold("Detail Hasil")], is_header=True, align="center")]]
            # emoji per nama metrik (berlaku buat semua module yang pake send_rich)
            _KEY_EMO = {
                "Status": ("emo_sukses", "✅"), "Versi": ("emo_proses", "⌨"),
                "Uptime": ("emo_uptime", "⌛"),                "Mute": ("emo_mute", "🔈"),
                "Host": ("emo_net", "🌐"), "Link": ("emo_link", "🔗"),
                "Direct": ("emo_direct", "➡️"), "Ukuran": ("emo_speed", "📊"),
                "Size": ("emo_speed", "📊"),
                "Tujuan": ("emo_profil", "👤"), "Metode": ("emo_cash", "💵"),
                "Cara bayar": ("emo_net", "🌐"), "Konfirmasi": ("emo_uptime", "⌛"),
                "Metode Bayar": ("emo_cash", "💵"),
                "OS": ("emo_net", "🌐"), "Kernel": ("emo_proses", "⌨"),
                "CPU": ("emo_speed", "📊"), "Architecture": ("emo_proses", "⌨"),
                "Load Average": ("emo_speed", "📊"), "RAM": ("emo_uptime", "⌛"),
                "Swap": ("emo_uptime", "⌛"), "Disk": ("emo_klip", "📂"),
                "Python": ("emo_proses", "⌨"), "Pyrogram": ("emo_proses", "⌨"),
                "Provider": ("emo_net", "🌐"), "isp": ("emo_net", "🌐"),
                "Server": ("emo_net", "🌐"), "Download": ("emo_down", "🔽"),
                "Upload": ("emo_up", "🔼"), "name": ("emo_profil", "🥸"),
                "country": ("emo_net", "🌐"),
                "Mode": ("emo_mode", "⚙️"), "Title": ("emo_klip", "🎵"),
                "Judul": ("emo_klip", "🎵"), "Duration": ("emo_uptime", "⌛"),
                "Durasi": ("emo_uptime", "⌛"), "Channel": ("emo_net", "🌐"),
                "Kanal": ("emo_net", "🌐"), "Ping": ("emo_speed", "📊"),
                "Posisi": ("emo_speed", "📊"), "Chat": ("emo_msg", "💬"),
                "Owner": ("emo_owner", "💎"), "Pengguna": ("emo_profil", "🥸"),
                "Total Plugin": ("emo_speed", "📊"), "Plugin": ("emo_speed", "📊"),
                "Kategori": ("emo_klip", "📂"), "Prefix": ("emo_proses", "✏️"),
                "Paket": ("emo_owner", "💎"), "Waktu Proses": ("emo_uptime", "⌛"),
                "ID Chat": ("emo_warn", "🆔"), "Detail": ("emo_net", "🔍"),
                "Informasi": ("emo_klip", "📂"), "Metrik": ("emo_speed", "📊"),
            }
            for k, v in rows:
                k = str(k).strip()
                emo_key, emo_fb = _KEY_EMO.get(k, ("emo_speed", "📍"))
                trows.append([rp.table_cell([_ce(emo_key, emo_fb), f" {k}"], align="left"),
                              rp.table_cell(str(v), align="center")])

            blocks = [
                rp.heading([_ce("emo_robot", "🤖"), " ", rp.bold(title)], size=1),
                rp.divider(),
            ]
            # Blok media (video/foto) di atas tabel kalau ada
            if media_file:
                try:
                    from pyrogram.types import InputMediaVideo, InputMediaPhoto
                    if media_type == "photo":
                        blocks.append(rp.photo_block(InputMediaPhoto(media_file)))
                    else:
                        blocks.append(rp.video_block(InputMediaVideo(media_file)))
                except Exception as me:
                    self.logger.warning(f"rich media block failed: {me!r}")
            blocks.append(rp.table(trows, bordered=True, striped=True, compact=False))
            # Blok tambahan custom (misal list checkbox) — setelah tabel
            for eb in (extra_blocks or []):
                blocks.append(eb)
            if note:
                # Blockquote (garis biru vertikal)
                blocks.append(rp.expandable_quote(rp.italic(note)))

            # Tombol rich: Tutup (merah) + custom tambahan
            rich_btns = [rp.btn("Tutup", callback_data=b"0", style=ButtonStyle.DANGER)]
            for btext, bdata, bstyle in (buttons or []):
                rich_btns.append(rp.btn(btext, callback_data=bdata, style=bstyle or ButtonStyle.PRIMARY))
            blocks.append(rp.buttons(*rich_btns))

            rich_raw = await rp.blocks_message(*blocks).write(client=bot)

            return await self._dispatch_rich(event, rich_raw, query_prefix)
        except Exception as e:
            self.logger.warning(f"send_rich failed, fallback html: {e.__class__.__name__}: {e}")
            return False

    def fmtbar(
        self,
        current: int,
        total: int,
        bars: int = 8,
        empty: str = chr(9633),
        fill: str = chr(9635),
    ) -> str:
        fillbar = round(current / total * bars)
        percent = f"{(current / total * 100):.2f}".rstrip("0").rstrip(".")
        return f"[ {fill * fillbar + empty * (bars - fillbar)} ] {percent}%"

    def fmtbyte(self, byte: int, si: bool = False) -> str:
        if si:
            units = (
                ("TB", 1000**4),
                ("GB", 1000**3),
                ("MB", 1000**2),
                ("KB", 1000),
                ("B", 1),
            )
        else:
            units = (
                ("TiB", 1024**4),
                ("GiB", 1024**3),
                ("MiB", 1024**2),
                ("KiB", 1024),
                ("B", 1),
            )

        for unit, factor in units:
            if byte >= factor:
                value = f"{(byte / factor):.2f}".rstrip("0").rstrip(".")
                return f"{value} {unit}"

        return "-"

    def fmtexc(self) -> str:
        exc = traceback.TracebackException(*sys.exc_info())
        fmt = exc.exc_type.__name__
        if exc._str:
            fmt += f":\n  {exc._str}"

        ftb = traceback.format_list(
            f for f in exc.stack if "/site-packages/" in f.filename
        )
        if ftb:
            fmt += f"\n\nTraceback:\n{''.join(ftb)}"

        return fmt

    def fmthelp(self, data: object) -> str:
        if isinstance(data, dict):
            res = [
                f"{' ' * 4}• <b>{k}</b>\n{' ' * 6}<code>{html.escape(v)}</code>"
                for k, v in data.items()
            ]
            return "\n".join(res)
        elif isinstance(data, list):
            return "\n".join([f"{' ' * 4}• <b>{i}</b>" for i in data])

        return f"{' ' * 4}<b>{data}</b>"

    def fmtmsg(
        self, head: str, data: object = None, foot: str = "", msgs: str = ""
    ) -> str:
        body = ""
        if isinstance(data, dict):
            padd = max((len(str(k)) for k in data.keys()), default=0)
            body = "\n".join(
                f"  <code>{html.escape(str(k)).ljust(padd)}</code> : <code>{html.escape(str(v))}</code>"
                for k, v in data.items()
            )
        elif isinstance(data, (list, set, tuple)):
            body = "\n".join(
                f"  <code>{n}</code>. <code>{html.escape(str(item))}</code>"
                for n, item in enumerate(data, start=1)
            )
        elif data:
            body = f"  <code>{html.escape(str(data))}</code>"

        text = [f"<b>{head}</b>"]
        if body:
            text.append(body)

        if msgs:
            text.append(f"<blockquote expandable>{html.escape(str(msgs))}</blockquote>")

        if foot:
            text.append(f"<b><blockquote>{html.escape(str(foot))}</blockquote></b>")

        return "\n\n".join(text)

    def fmtsec(self, sec: object, part: int = 3, human: bool = False) -> str:
        if isinstance(sec, datetime.timedelta):
            delta = sec
        elif isinstance(sec, datetime.datetime):
            delta = datetime.datetime.now(datetime.UTC) - sec.astimezone(datetime.UTC)
        elif isinstance(sec, (float, int)):
            delta = datetime.timedelta(seconds=sec)
        else:
            raise TypeError

        total = int(delta.total_seconds())
        micro = delta.microseconds
        units = (
            ("Week", 60**2 * 24 * 7),
            ("Day", 60**2 * 24),
            ("Hour", 60**2),
            ("Minute", 60),
            ("Second", 1),
        )
        parts = []
        for unit, second in units:
            value, total = divmod(total, second)
            if value:
                parts.append(f"{value} {unit}{'' if value == 1 else 's'}")

            if len(parts) >= part:
                break

        if len(parts) < part and not human:
            ms, us = divmod(micro, 1000)
            if ms:
                parts.append(f"{ms} ms")

            if us and len(parts) < part:
                parts.append(f"{us} µs")

        return ", ".join(parts) if parts else "-"


def ce(key: str, fallback: str):
    """Custom emoji premium (via inline) dengan fallback standar."""
    import richpyro as rp

    from selfbot.emo_prem import CUSTOM_EMOJI_IDS

    cid = CUSTOM_EMOJI_IDS.get(key)
    return rp.custom_emoji(str(cid), fallback) if cid else fallback
