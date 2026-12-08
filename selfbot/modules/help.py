import asyncio
import contextlib
import html
import random
import re
import sys

import pyrogram
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.raw import functions as rawfn
from pyrogram.raw.types import (
    InputBotInlineMessageRichMessage,
    InputBotInlineResult,
)
from pyrogram.types import (
    CallbackQuery,
    InlineQuery,
    InputRichBlockParagraph,
    InputRichBlockPreformatted,
    InputRichBlockTable,
    InputRichBlockButtons,
    RichMessageButton,
    InputRichMessage,
    Message,
    RichBlockTableCell,
    RichTextBold,
)

from selfbot import __version__
from selfbot.listener import handler, reply
from selfbot.module import Module
from selfbot.apis import FERDEV_ANIMEQUOTE, FERDEV_APIKEY


from pyrogram import raw as _praw
from pyrogram.types.messages_and_media.rich_text import (
    RichText as _RichText,
)


class RichTextCopyable(_RichText):
    """Monospace + tombol copy (raw TextCode, bukan TextFixed)."""

    def __init__(self, text: str):
        super().__init__()
        self.text = text

    async def write(self, client):
        return _praw.types.TextFixed(text=await _RichText._write(client, self.text))


pattern = re.compile(r"^help/?(mod|info|page|cat|catpage)?(?:/([\w\-]+))?$")


class Help(Module):
    name = "Selfbot Help"
    cmds = "help(/{name})?"
    desc = {"name": "String", "?": "Optional", "e.g.": "help/debug"}
    mods, maps, ikbs = {}, {}, []

    # Kategori + emoji per modul (key = nama file modul, lowercase)
    # catatan: icon = EMOJI SAJA (jangan dikasih nama kategori, ntar dobel di tombol)
    CATEGORY = {
        # Tools & utilitas
        "admintool": ("", "Admin"),
        "qris": ("", "Admin"),
        "purge": ("", "Admin"),
        "delete": ("", "Admin"),
        "pmbl": ("", "Admin"),
        "broadcast": ("", "Chat"),
        "notes": ("", "Chat"),
        "quotly": ("", "Chat"),
        # Media & unduhan
        "toss": ("", "Unduhan"),
        "scrapr": ("", "Unduhan"),
        "ytmp3": ("", "Unduhan"),
        "upload": ("", "Unduhan"),
        "sticker": ("", "Kreatif"),
        "brat": ("", "Kreatif"),
        "ppcouple": ("", "Kreatif"),
        "screenshot": ("", "Kreatif"),
        # Anime & hiburan
        "animepic": ("", "Anime"),
        "animequote": ("", "Anime"),
        "aniquotes": ("", "Anime"),
        # Info & sistem
        "alive": ("", "Info"),
        "info": ("", "Info"),
        "ping": ("", "Info"),
        "sysinfo": ("", "Info"),
        "speedtest": ("", "Info"),
        "pinsearch": ("", "Riset & Pencarian"),
        "genai": ("", "Chat"),
        # Sistem / dev
        "debug": ("", "Sistem"),
        "restart": ("", "Sistem"),
        "terminal": ("", "Sistem"),
        "sendmod": ("", "Sistem"),
        "call": ("", "Help"),
        "sgb": ("", "Help"),
        "music": ("", "Help"),
        "tts": ("", "Help"),
        "help": ("", "Help"),
    }

    @staticmethod
    def _ce(key: str, fallback: str):
        """Custom emoji premium (via inline) dengan fallback standar."""
        import richpyro as rp
        from selfbot.emo_prem import CUSTOM_EMOJI_IDS

        cid = CUSTOM_EMOJI_IDS.get(key)
        return rp.custom_emoji(str(cid), fallback) if cid else fallback

    def _cat(cls, key: str) -> tuple:
        """Balikin (emoji_kategori, nama_kategori) buat modul."""
        icon, cname = cls.CATEGORY.get(key, ("", "Lainnya"))
        return (icon, cname)

    async def on_started(self) -> None:
        mods, page = [mod for mod in self.client.modules.values()], []
        for i, mod in enumerate(mods):
            name = mod.__class__.__name__.lower()
            self.maps[name] = len(self.ikbs)
            self.mods[name] = (
                f"<b>{mod.name}</b>\n\n{' ' * 2}<b>Pattern</b>"
                f"\n{' ' * 4}<code>{html.escape(mod.cmds)}</code>"
                f"\n\n{self.fmthelp(mod.desc)}"
            )
            page.append((mod.__class__.__name__, "data", f"help/mod/{name}".encode(), "B"))
            if len(page) == 4:
                self.ikbs.append([page[i : i + 2] for i in range(0, 4, 2)])
                page = []

        if page:
            self.ikbs.append([page[i : i + 2] for i in range(0, len(page), 2)])

    @handler(filters.regex(pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        _, res = await asyncio.gather(
            self.respond(event, "<code>...</code>"),
            event._client.get_inline_bot_results(
                self.client.bot.me.id, event.content
            ),
        )
        await asyncio.gather(
            event.reply_inline_bot_result(
                res.query_id,
                res.results[0].id,
            ),
            event.delete(),
        )

    @handler(filters.regex(pattern), 2)
    async def on_inline_query(self, event: InlineQuery) -> None:
        parts = event.query.split("/")
        # help/cat/<nama_kategori> -> daftar modul di kategori itu
        if len(parts) == 3 and parts[1] == "cat":
            cat_key = parts[2].strip().lower()
            quote = await self._get_quote()
            try:
                await self._answer_rich(event, quote, category=cat_key)
                return
            except Exception as e:
                with contextlib.suppress(Exception):
                    import traceback as _tb

                    self.logger.warning(
                        f"help cat rich failed: {e!r}\n{_tb.format_exc()}"
                    )
            return

        if len(event.query.split("/")) == 2 and parts[1] != "cat":
            name = event.query.split("/")[1].strip().lower()
            if name in self.mods:
                await self.answer(
                    event,
                    self.ikm(
                        [
                            ("« Back", "data", f"help/page/{self.maps[name]}"),
                            ("Tutup", "data", b"0"),
                        ]
                    ),
                    self.mods[name],
                )
                return

            names = [
                f"  {n}. <code>{i}</code>" for n, i in enumerate(self.client.modules, 1)
            ]
            await self.answer(
                event,
                self.ikm(("Tutup", "data", b"0"))
                (
                    f"<code>No Module with Name '{name}'</code>\n\n"
                    "<b>Available Modules:</b>\n"
                    + "\n".join(names)
                    + "\n\n"
                    "Get with Prefix '<code>help/</code>'\n"
                    "<b>e.g.</b> <code>help/debug</code>"
                ),
            )
            return

        quote = await self._get_quote()
        try:
            self.logger.info(f"help rich answering: query={event.query!r}")
            await self._answer_rich(event, quote)
            self.logger.info("help rich answered OK")
            return
        except Exception as e:
            import traceback as _tb
            self.logger.warning(f"help rich inline failed: {e!r}\n{_tb.format_exc()}")
        header = self._build_header(quote)
        self.logger.info("help FALLBACK html dikirim")
        await self.answer(event, self.ikm(self.build()), header)

    def _rich_blocks(
        self, quote: str, page: int = 0, category: str = ""
    ) -> list:
        # Mode 2: daftar modul di satu kategori
        if category:
            return self._blocks_by_category(quote, category)

        # Mode 1 (utama): DAFTAR KATEGORI — klik salah satu buat lihat modulnya
        return self._blocks_category_index(quote, page)

    def _group_by_category(self) -> dict:
        """Kelompokkan modul: {nama_kategori: (icon, [modul, ...])}"""
        groups: dict = {}
        for mod in self.client.modules.values():
            icon, cname = self._cat(mod.__class__.__name__.lower())
            if cname not in groups:
                groups[cname] = (icon, [])
            groups[cname][1].append(mod)
        return groups

    def _blocks_category_index(self, quote: str, page: int = 0) -> list:
        """Halaman utama: tabel info + collapsible + grid tombol kategori (3 per baris)."""
        import richpyro as rp

        from pyrogram.enums import ButtonStyle as _BS

        from selfbot.methods.format import ce

        groups = self._group_by_category()
        ordered = sorted(groups.items(), key=lambda kv: kv[0].lower())
        total_mods = sum(len(v[1]) for _, v in ordered)

        me = self.client.app.me
        trows = [
            [
                rp.table_cell([ce("emo_net", "🔍"), " ", rp.bold("Detail")], is_header=True, align="center"),
                rp.table_cell([ce("emo_klip", "📂"), " ", rp.bold("Informasi")], is_header=True, align="center"),
            ],
            [rp.table_cell([ce("emo_profil", "👤"), " Pengguna"], align="left"),
             rp.table_cell(me.first_name or str(me.id), align="center")],
            [rp.table_cell([ce("emo_owner", "💎"), " Paket"], align="left"),
             rp.table_cell(rp.bold("Selfbot"), align="center")],
            [rp.table_cell([ce("emo_proses", "✏️"), " Prefix"], align="left"),
             rp.table_cell("Tanpa prefix", align="center")],
            [rp.table_cell([ce("emo_speed", "😎"), " Total Plugin"], align="left"),
             rp.table_cell(str(total_mods), align="center")],
            [rp.table_cell([ce("emo_uptime", "🗂"), " Kategori"], align="left"),
             rp.table_cell(str(len(ordered)), align="center")],
        ]

        blocks = [
            rp.heading([ce("emo_robot", "🤖"), " ", rp.bold("Menu Bantuan Selfbot")], size=1),
            rp.divider(),
            rp.table(trows, bordered=True, striped=True, compact=False),
            rp.details(
                [ce("emo_msg", "💬"), " ", rp.bold("Silakan pilih kategori di bawah ini:")],
                rp.para(rp.italic(f"{len(ordered)} kategori · {total_mods} modul")),
            ),
        ]

        # Grid tombol kategori: 3 per baris — emoji custom di teks tombol
        btns = []
        for cname, (icon, mods) in ordered:
            key = cname.lower().replace(" ", "-").replace("&", "")
            emo_key, emo_fb = {
                "Admin": ("emo_warn", "⚠️"), "Chat": ("emo_msg", "💬"),
                "Unduhan": ("emo_down", "📂"), "Kreatif": ("emo_klip", "🎵"),
                "Anime": ("emo_robot", "👀"), "Info": ("emo_uptime", "⏰"),
                "Riset & Pencarian": ("emo_net", "🔍"), "Sistem": ("emo_proses", "⌨"),
                "Help": ("emo_sukses", "✅"),
            }.get(cname, ("emo_klip", "📎"))
            btns.append(
                rp.btn(
                    [self._ce(emo_key, emo_fb), f" {cname} {len(mods)}"],
                    callback_data=f"help/cat/{key}".encode(),
                    style=_BS.PRIMARY,
                )
            )
        for i in range(0, len(btns), 3):
            blocks.append(rp.buttons(*btns[i : i + 3], align="center"))

        blocks.append(
            rp.buttons(
                rp.btn("Tutup", callback_data=b"0", style=_BS.DANGER),
                RichMessageButton(
                    text="🌐 Channel",
                    style=_BS.SUCCESS,
                    url="https://t.me/wass4pbruh",
                ),
                align="center",
            )
        )
        if quote:
            blocks.append(rp.para(rp.spoiler(re.sub(r"<[^>]+>", "", quote))))
        return blocks

    def _blocks_by_category(self, quote: str, category: str) -> list:
        """Halaman kategori: accordion modul di kategori itu + tombol kembali."""
        import richpyro as rp

        groups = self._group_by_category()
        target, icon, cname_real = None, "", category.title()
        for cname, (ic, mods) in groups.items():
            if cname.lower().replace(" ", "-").replace("&", "") == category:
                target, icon, cname_real = mods, ic, cname
                break
        if target is None:
            target, cname_real = [], category.title()

        # emoji kategori (NewsEmoji) sesuai fungsinya — bukan emo_klip semua
        _cat_emo = {
            "Admin": ("emo_warn", "⚠️"), "Chat": ("emo_msg", "💬"),
            "Unduhan": ("emo_down", "📂"), "Kreatif": ("emo_klip", "🎵"),
            "Anime": ("emo_robot", "👀"), "Info": ("emo_uptime", "⏰"),
            "Riset & Pencarian": ("emo_net", "🔍"), "Sistem": ("emo_proses", "⌨"),
            "Help": ("emo_sukses", "✅"),
        }
        emo_key, emo_fb = _cat_emo.get(cname_real, ("emo_klip", "📂"))
        head_emo = self._ce(emo_key, emo_fb)
        blocks = [
            rp.heading([head_emo, " ", rp.bold(cname_real)], size=1),
            rp.para(rp.italic(f"{len(target)} modul di kategori ini")),
        ]

        for mod in sorted(target, key=lambda x: str(x.name)):
            name = mod.name or "?"
            if len(name) > 40:
                name = name[:39] + "…"
            trows = [[
                rp.table_cell(rp.bold("Perintah"), is_header=True, align="left"),
                rp.table_cell(rp.bold("Keterangan"), is_header=True, align="left"),
            ]]
            desc = getattr(mod, "desc", None)
            cmds_raw = (getattr(mod, "cmds", "") or "").strip()
            if isinstance(desc, dict) and desc:
                for k, v in desc.items():
                    trows.append([rp.table_cell(str(k), align="left"), rp.table_cell(str(v), align="left")])
            elif cmds_raw:
                trows.append([rp.table_cell(cmds_raw, align="left"), rp.table_cell("-", align="left")])
            else:
                trows.append([rp.table_cell("-", align="left"), rp.table_cell("-", align="left")])
            summary = rp.bold(name)
            blocks.append(rp.details(summary, rp.table(trows, bordered=True)))

        blocks.append(rp.divider())
        blocks.append(
            rp.buttons(
                rp.btn(
                    "Kembali",
                    callback_data=b"help/cat/back",
                    style=rp.Style.SUCCESS,
                ),
                rp.btn("Tutup", callback_data=b"0", style=rp.Style.DANGER),
                align="center",
            )
        )
        if quote:
            blocks.append(rp.para(rp.spoiler(re.sub(r"<[^>]+>", "", quote))))
        return blocks

    async def _answer_rich(
        self, event: InlineQuery, quote: str, category: str = ""
    ) -> None:
        bot = self.client.bot
        blocks = self._rich_blocks(quote, category=category)
        title = (
            "Menu Bantuan Selfbot"
            if not category
            else f"Bantuan: {category.title()}"
        )
        rich_raw = await InputRichMessage(blocks=blocks).write(client=bot)
        await bot.invoke(
            rawfn.messages.SetInlineBotResults(
                query_id=int(event.id),
                results=[
                    InputBotInlineResult(
                        id=str(event.id),
                        type="article",
                        title=title,
                        send_message=InputBotInlineMessageRichMessage(
                            rich_message=rich_raw,
                        ),
                    )
                ],
                cache_time=0,
            )
        )

    @handler(filters.regex(pattern), 4)
    async def on_inline_callback(self, event: CallbackQuery) -> None:
        act, val = pattern.match(event.data).groups()

        # Rich path: callback dari rich message (inline_message_id, event.message=None)
        if event._client is self.client.bot and getattr(
            event, "inline_message_id", None
        ):
            await event.answer()
            try:
                if act == "info":
                    await event.answer()
                    with contextlib.suppress(Exception):
                        import pyrogram as _pg
                        await self._edit_inline_rich(
                            event,
                            await InputRichMessage(
                                blocks=[
                                    InputRichBlockParagraph(
                                        text=RichTextBold(f"ℹSelfbot v{__version__}")
                                    ),
                                    InputRichBlockParagraph(
                                        text=(
                                            f"Pyrogram {_pg.__version__} · "
                                            f"Python {sys.version.split()[0]} · "
                                            f"{len(self.client.modules)} Modul · "
                                            f"{len(self.ikbs)} Halaman"
                                        )
                                    ),
                                ]
                            ).write(client=self.client.bot),
                            None,
                        )
                    return
                if act == "mod":
                    rich_raw = await InputRichMessage(
                        blocks=self._mod_rich_blocks(val)
                    ).write(client=self.client.bot)
                    # Detail modul polos: tanpa tombol apa pun
                    await self._edit_inline_rich(event, rich_raw, None)
                    return
                if act == "catpage":
                    quote = await self._get_quote()
                    rich_raw = await InputRichMessage(
                        blocks=self._blocks_category_index(quote, int(val))
                    ).write(client=self.client.bot)
                    await self._edit_inline_rich(event, rich_raw, None)
                    return
                if act == "cat":
                    if val == "back":
                        # Kembali ke index kategori
                        quote = await self._get_quote()
                        await self._navigate(
                            event,
                            self._rich_blocks(quote),
                            "help",
                        )
                        return
                    # Buka halaman kategori
                    quote = await self._get_quote()
                    await self._navigate(
                        event,
                        self._rich_blocks(quote, category=val),
                        f"help/cat/{val}",
                    )
                    return
                page = int(val)
                quote = await self._get_quote()
                rich_raw = await InputRichMessage(
                    blocks=self._rich_blocks(quote, page)
                ).write(client=self.client.bot)
                await self._edit_inline_rich(event, rich_raw, None)
                return
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"help rich callback failed: {e!r}")
            return

        act, val = pattern.match(event.data).groups()
        if act == "info":
            await event.answer(
                (
                    f"Selfbot v{__version__}\n"
                    f"Pyrogram {pyrogram.__version__}\n"
                    f"Python {sys.version.split()[0]}\n"
                    f"\n    {len(self.client.handlers)} Handlers"
                    f"\n    {len(self.client.listeners)} Listeners"
                    f"\n    {len(self.client.modules)} Modules"
                    f"\n\n{len(self.ikbs)} Pages"
                ),
                show_alert=True,
            )
            return

        if act == "mod":
            page = self.maps.get(val, 0)
            await self.respond(
                event,
                self.mods[val],
                reply_markup=self.ikm(
                    [
                        ("« Back", "data", f"help/page/{page}".encode(), "B"),
                        ("Tutup", "data", b"0"),
                    ]
                ),
            )
            return

        quote = await self._get_quote()
        header = self._build_header(quote)
        await self.respond(
            event, header, reply_markup=self.ikm(self.build(int(val)))
        )

    def _mod_rich_blocks(self, name: str) -> list:
        mod = self.client.modules.get(name)
        if mod is None:
            for key, m in self.client.modules.items():
                if key.lower() == name.lower():
                    mod = m
                    break
        blocks = [
            InputRichBlockParagraph(
                text=RichTextBold(mod.name if mod else name.title())
            ),
        ]
        if mod:
            blocks.append(
                InputRichBlockPreformatted(
                    text=RichTextCopyable(mod.cmds), language="bash"
                )
            )
            desc = mod.desc
            if isinstance(desc, dict):
                rows = [
                    [
                        RichBlockTableCell(text=RichTextBold(str(k))),
                        RichBlockTableCell(text=str(v)),
                    ]
                    for k, v in desc.items()
                ]
                if rows:
                    blocks.append(
                        InputRichBlockTable(
                            rows, is_bordered=True, is_striped=True, is_compact=False
                        )
                    )
            elif desc:
                blocks.append(InputRichBlockParagraph(text=str(desc)))
        return blocks

    async def _is_private_chat(self, event: CallbackQuery) -> bool:
        """True kalau kartu inline-nya ada di chat pribadi.

        Edit inline message cuma mempertahankan custom emoji di chat
        pribadi (bug Telegram: di grup emoji di-downgrade, lihat
        tdlib/telegram-bot-api#880).
        """
        try:
            cid, mid = self.ids(event.inline_message_id)
            app = self.client.app
            if app is None:
                return False
            msgs = await app.get_messages(cid, mid)
            if msgs and getattr(msgs.chat, "type", None) is not None:
                t = str(msgs.chat.type)
                return "PRIVATE" in t or msgs.chat.type == 1
        except Exception:
            pass
        return False

    async def _resend_inline(self, event: CallbackQuery, query: str) -> None:
        """Kirim kartu BARU via inline (emoji utuh) + hapus pesan lama."""
        app = self.client.app
        if app is None:
            raise RuntimeError("app client tidak tersedia")
        res = await app.get_inline_bot_results(self.client.bot.me.id, query)
        if not res.results:
            raise RuntimeError(f"inline results kosong utk query={query!r}")
        cid, mid = self.ids(event.inline_message_id)
        await app.send_inline_bot_result(cid, res.query_id, res.results[0].id)
        await app.delete_messages(cid, mid)

    async def _navigate(self, event: CallbackQuery, blocks, query: str) -> None:
        """Edit (private, emoji aman) / grup: edit teks HTML + <emoji> (celah
        #1099) — emoji premium utuh; fallback resend kalau edit gagal."""
        if await self._is_private_chat(event):
            rich_raw = await InputRichMessage(blocks=blocks).write(client=self.client.bot)
            await self._edit_inline_rich(event, rich_raw, None)
            return
        try:
            html_text, buttons = self._html_from_blocks(blocks)
            markup = None
            if buttons:
                from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

                rows = [
                    [
                        InlineKeyboardButton(text, callback_data=data)
                        for text, data in buttons[i : i + 3]
                    ]
                    for i in range(0, len(buttons), 3)
                ]
                markup = InlineKeyboardMarkup(rows)
            await self.client.bot.edit_inline_text(
                event.inline_message_id,
                html_text,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
                disable_web_page_preview=True,
            )
        except Exception as e:
            self.logger.warning(f"edit grup via HTML gagal → resend: {e.__class__.__name__}: {e}")
            await self._resend_inline(event, query)

    def _rt_html(self, rt) -> str:
        """RichText → HTML dengan <emoji id> (custom emoji via jalur teks)."""
        import html as _html

        from pyrogram.types import (
            RichTextAnchorLink,
            RichTextBold,
            RichTextCode,
            RichTextCustomEmoji,
            RichTextItalic,
            RichTextMarked,
            RichTextSpoiler,
            RichTextStrikethrough,
            RichTextUnderline,
            RichTextUrl,
        )

        if rt is None:
            return ""
        if isinstance(rt, str):
            return _html.escape(rt)
        if isinstance(rt, list):
            return "".join(self._rt_html(x) for x in rt)
        if isinstance(rt, RichTextCustomEmoji):
            alt = _html.escape(rt.alternative_text or "")
            return f'<emoji id="{rt.custom_emoji_id}">{alt}</emoji>'
        inner = self._rt_html(getattr(rt, "text", None))
        if isinstance(rt, RichTextBold):
            return f"<b>{inner}</b>"
        if isinstance(rt, RichTextItalic):
            return f"<i>{inner}</i>"
        if isinstance(rt, RichTextUnderline):
            return f"<u>{inner}</u>"
        if isinstance(rt, RichTextStrikethrough):
            return f"<s>{inner}</s>"
        if isinstance(rt, RichTextSpoiler):
            return f"<spoiler>{inner}</spoiler>"
        if isinstance(rt, RichTextMarked):
            return f"<code>{inner}</code>"
        if isinstance(rt, RichTextCode):
            return f"<code>{inner}</code>"
        if isinstance(rt, (RichTextAnchorLink, RichTextUrl)):
            url = getattr(rt, "url", "")
            return f'<a href="{_html.escape(str(url))}">{inner}</a>'
        return inner

    def _html_from_blocks(self, blocks) -> tuple[str, list]:
        """Konversi blok rich → (html_text, [(text, callback_data), ...])."""
        import html as _html

        from pyrogram.types import (
            InputRichBlockBlockQuotation,
            InputRichBlockButtons,
            InputRichBlockDivider,
            InputRichBlockFooter,
            InputRichBlockList,
            InputRichBlockListItem,
            InputRichBlockParagraph,
            InputRichBlockPreformatted,
            InputRichBlockPullQuotation,
            InputRichBlockSectionHeading,
            InputRichBlockTable,
        )

        lines: list[str] = []
        buttons: list[tuple[str, str]] = []
        for b in blocks:
            if isinstance(b, InputRichBlockButtons):
                for btn in getattr(b, "buttons", []):
                    data = getattr(btn, "callback_data", None)
                    if data:
                        # teks tombol = plain text, gak di-parse HTML →
                        # pakai emoji fallback polos, bukan tag <emoji id>
                        raw = getattr(btn, "text", "")
                        label = getattr(raw, "alternative_text", None) or self._rt_html(raw)
                        label = re.sub(r'<emoji id="[^"]*">(.*?)</emoji>', r"\1", label)
                        buttons.append((label, data))
            elif isinstance(b, InputRichBlockTable):
                for row in getattr(b, "cells", []):
                    parts = [self._rt_html(getattr(c, "text", None)) for c in row]
                    lines.append(" | ".join(p for p in parts if p))
            elif isinstance(b, InputRichBlockList):
                for item in getattr(b, "items", []):
                    inner = " ".join(self._rt_html(getattr(sb, "text", None)) or "" for sb in getattr(item, "blocks", []))
                    lines.append(f"• {inner.strip() or self._rt_html(getattr(item, 'text', None))}")
            elif isinstance(b, InputRichBlockListItem):
                inner = " ".join(self._rt_html(getattr(sb, "text", None)) or "" for sb in getattr(b, "blocks", []))
                lines.append(f"• {inner.strip()}")
            elif isinstance(b, (
                InputRichBlockBlockQuotation,
                InputRichBlockPullQuotation,
            )):
                lines.append(f"<blockquote>{self._rt_html(getattr(b, 'text', None))}</blockquote>")
            elif isinstance(b, InputRichBlockPreformatted):
                lines.append(f"<pre>{self._rt_html(getattr(b, 'text', None))}</pre>")
            elif isinstance(b, InputRichBlockDivider):
                lines.append("—")
            elif isinstance(b, (InputRichBlockParagraph, InputRichBlockSectionHeading, InputRichBlockFooter)):
                text = self._rt_html(getattr(b, "text", None))
                if isinstance(b, InputRichBlockSectionHeading):
                    text = f"<b>{text}</b>"
                lines.append(text)
            else:
                text = self._rt_html(getattr(b, "text", None))
                if text:
                    lines.append(text)
        return "\n".join(line for line in lines if line), buttons

    async def _edit_inline_rich(self, event: CallbackQuery, rich, markup=None) -> None:
        from pyrogram.utils import unpack_inline_message_id

        inline_id = unpack_inline_message_id(event.inline_message_id)
        # markup bisa InlineKeyboardMarkup (biasa) atau blok rich — rich TIDAK
        # boleh di-.write(), langsung diteruskan ke rich_message utama
        if isinstance(markup, InputRichBlockButtons):
            markup_raw = None
            rich.blocks.append(markup)
        else:
            markup_raw = await markup.write(self.client.bot) if markup else None
        await self.client.bot.invoke(
            rawfn.messages.EditInlineBotMessage(
                id=inline_id,
                rich_message=rich,
                reply_markup=markup_raw,
            )
        )

    def _build_header(self, quote: str = "") -> str:
        header = (
            f"<b>Selfbot Modules</b>\n\n"
            f"<blockquote>"
            f"<code>Version </code> : <code>{__version__}</code>\n"
            f"<code>Pyrogram</code> : <code>{pyrogram.__version__}</code>\n"
            f"<code>Python  </code> : <code>{sys.version.split()[0]}</code>\n"
            f"<code>Modules </code> : <code>{len(self.client.modules)}</code>"
            f"</blockquote>"
        )
        if quote:
            header += f"\n\n<blockquote>{quote}</blockquote>"
        return header

    async def _get_quote(self) -> str:
        try:
            resp = await self.client.http.get(
                FERDEV_ANIMEQUOTE,
                params={"apikey": FERDEV_APIKEY},
                timeout=5,
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and data:
                    q = random.choice(data)
                    text = html.escape(q.get("quote", ""))
                    char = html.escape(q.get("char", ""))
                    anime = html.escape(q.get("from_anime", ""))
                    return f"<i>\"{text}\"</i>\n— <b>{char}</b> ({anime})"
        except Exception:
            pass
        return ""

    def build(self, page: int = 0) -> list:
        idx = max(0, min(page, len(self.ikbs) - 1))
        ikb = self.ikbs[idx][:]
        ikb.append([("ℹInfo", "data", b"help/info")])
        nav = []
        if idx > 0:
            nav.append((f"« ({idx})", "data", f"help/page/{idx - 1}".encode(), "G"))

        nav.append(("Tutup", "data", b"0"))
        if idx < len(self.ikbs) - 1:
            nav.append((f"({idx + 2}) »", "data", f"help/page/{idx + 1}".encode(), "G"))

        ikb.append(nav)
        return ikb
