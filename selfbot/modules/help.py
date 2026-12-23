import asyncio
import contextlib
import html
import random
import re
import sys

import pyrogram
from pyrogram import filters
from pyrogram import types
from selfbot.emo_prem import ce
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
from pyrogram.types.messages_and_media.rich_text import RichTextCode

from selfbot import __version__
from selfbot.listener import handler, reply
from selfbot.module import Module
from selfbot.apis import FERDEV_ANIMEQUOTE, FERDEV_APIKEY


pattern = re.compile(r"^help/?(mod|info|page|cat|catpage)?(?:/([\w\-]+))?$")


HELP_HEADER_URL = "https://i.pinimg.com/736x/0d/f4/65/0df465d1e98239ecb6283400605fc813.jpg"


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
        "ttlguard": ("", "Admin"),
        "broadcast": ("", "Chat"),
        "notes": ("", "Chat"),
        "quotly": ("", "Chat"),
        # Media & unduhan
        "toss": ("", "Unduhan"),
        "scrapr": ("", "Unduhan"),
        "ytmp3": ("", "Unduhan"),
        "resaver": ("", "Unduhan"),
        "restrictedsaver": ("", "Unduhan"),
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
        """Emoji biasa — custom emoji premium sudah dibuang."""
        return fallback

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
        # help/mod/<nama> / help/catpage/<n> / help/page/<n> -> kartu rich utk
        # resend di grup (bug #880: edit inline di grup downgrade emoji)
        rich_dispatch = None
        if len(parts) == 3 and parts[1] == "mod":
            name = parts[2].strip().lower()
            if name in self.client.modules or any(
                k.lower() == name for k in self.client.modules
            ):
                rich_dispatch = await self._mod_rich_blocks(name)
                title = f"Bantuan: {name.title()}"
        elif len(parts) == 3 and parts[1] == "catpage":
            rich_dispatch = await self._blocks_category_index(
                await self._get_quote(), int(parts[2])
            )
            title = "Bantuan: Kategori"
        elif len(parts) == 3 and parts[1] == "page":
            rich_dispatch = await self._rich_blocks(
                await self._get_quote(), int(parts[2])
            )
            title = "Menu Bantuan Selfbot"
        if rich_dispatch is not None:
            try:
                await self._answer_rich(
                    event, "", blocks=rich_dispatch, title=title
                )
                return
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"help rich dispatch failed: {e!r}")
                return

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

    async def _header_photo(self):
        """file_id foto header (di-upload sekali, di-cache di DB).

        EditInlineBotMessage gak boleh upload media baru dari URL — harus
        InputPhoto (file_id) biar blok foto gak dibuang pas edit halaman.
        """
        if getattr(self, "_hdr_photo", None):
            return self._hdr_photo
        col = self.client.db["rich_photos"]
        doc = await col.find_one({"key": "help_header"})
        if doc:
            self._hdr_photo = doc["file_id"]
            return self._hdr_photo
        msg = await self.client.bot.send_photo(
            self.client.bot.me.id, HELP_HEADER_URL
        )
        self._hdr_photo = msg.photo.file_id
        await col.update_one(
            {"key": "help_header"},
            {"$set": {"file_id": self._hdr_photo}},
            upsert=True,
        )
        return self._hdr_photo

    async def _photo_block(self):
        from pyrogram.types import InputMediaPhoto
        from selfbot import rp

        return rp.photo_block(InputMediaPhoto(await self._header_photo()))

    async def _rich_blocks(
        self, quote: str, page: int = 0, category: str = ""
    ) -> list:
        # Mode 2: daftar modul di satu kategori
        if category:
            return await self._blocks_by_category(quote, category)

        # Mode 1 (utama): DAFTAR KATEGORI — klik salah satu buat lihat modulnya
        return await self._blocks_category_index(quote, page)

    def _group_by_category(self) -> dict:
        """Kelompokkan modul: {nama_kategori: (icon, [modul, ...])}"""
        groups: dict = {}
        for mod in self.client.modules.values():
            icon, cname = self._cat(mod.__class__.__name__.lower())
            if cname not in groups:
                groups[cname] = (icon, [])
            groups[cname][1].append(mod)
        return groups

    async def _blocks_category_index(self, quote: str, page: int = 0) -> list:
        """Halaman utama: tabel info + collapsible + grid tombol kategori (3 per baris)."""
        from selfbot import rp

        from pyrogram.enums import ButtonStyle as _BS

        from selfbot.emo_prem import ce

        groups = self._group_by_category()
        ordered = sorted(groups.items(), key=lambda kv: kv[0].lower())
        total_mods = sum(len(v[1]) for _, v in ordered)

        me = self.client.app.me
        trows = [
            [
                rp.table_cell([rp.bold("Detail")], is_header=True, align="center"),
                rp.table_cell([rp.bold("Informasi")], is_header=True, align="center"),
            ],
            [rp.table_cell([" Pengguna"], align="left"),
             rp.table_cell(me.first_name or str(me.id), align="center")],
            [rp.table_cell([" Paket"], align="left"),
             rp.table_cell(rp.bold("Selfbot"), align="center")],
            [rp.table_cell([" Prefix"], align="left"),
             rp.table_cell("Tanpa prefix", align="center")],
            [rp.table_cell([" Total Plugin"], align="left"),
             rp.table_cell(str(total_mods), align="center")],
            [rp.table_cell([" Kategori"], align="left"),
             rp.table_cell(str(len(ordered)), align="center")],
        ]


        blocks = [
            # Foto header ala kartu /start TgMusicBot (file_id, biar lolos edit)
            await self._photo_block(),
            rp.heading([rp.marked(rp.bold("Menu Bantuan Selfbot"))], size=2),
            rp.table(trows, bordered=True, striped=True, compact=False),
            rp.details(
                [rp.marked(rp.bold("Silakan pilih kategori di bawah ini:"))],
                rp.para(rp.italic(f"{len(ordered)} kategori · {total_mods} modul")),
            ),
        ]

        # Grid tombol kategori: 3 per baris — emoji custom di teks tombol
        btns = []
        for cname, (icon, mods) in ordered:
            key = cname.lower().replace(" ", "-").replace("&", "")
            btns.append(
                rp.btn(
                    f"{cname} {len(mods)}",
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
                    text="Channel",
                    style=_BS.SUCCESS,
                    url="https://t.me/wass4pbruh",
                ),
                align="center",
            )
        )
        if quote:
            blocks.append(rp.para(rp.spoiler(re.sub(r"<[^>]+>", "", quote))))
        return blocks

    async def _blocks_by_category(self, quote: str, category: str) -> list:
        """Halaman kategori: accordion modul di kategori itu + tombol kembali."""
        from selfbot import rp

        groups = self._group_by_category()
        target, _icon, cname_real = None, "", category.title()
        for cname, (ic, mods) in groups.items():
            if cname.lower().replace(" ", "-").replace("&", "") == category:
                target, _icon, cname_real = mods, ic, cname
                break
        if target is None:
            target, cname_real = [], category.title()


        blocks = [
            # Foto header ala kartu /start TgMusicBot (file_id, biar lolos edit)
            await self._photo_block(),
            rp.heading([rp.marked(rp.bold(cname_real))], size=2),
            rp.para(rp.italic(f"{len(target)} modul di kategori ini")),
        ]

        for mod in sorted(target, key=lambda x: str(x.name)):
            name = mod.name or "?"
            if len(name) > 40:
                name = name[:39] + "…"
            # Perintah sebagai blok kode — bisa langsung di-copy (tombol copy Telegram)
            inner = []
            cmds_raw = (getattr(mod, "cmds", "") or "").strip()
            if cmds_raw:
                inner.append(rp.preformatted(RichTextCode(text=cmds_raw), language="bash"))
            desc = getattr(mod, "desc", None)
            if isinstance(desc, dict) and desc:
                trows = [[
                    rp.table_cell(rp.bold("Param"), is_header=True, align="left"),
                    rp.table_cell(rp.bold("Keterangan"), is_header=True, align="left"),
                ]]
                for k, v in desc.items():
                    trows.append([rp.table_cell(str(k), align="left"), rp.table_cell(str(v), align="left")])
                inner.append(rp.table(trows, bordered=True))
            elif desc:
                inner.append(rp.para(str(desc)))
            summary = rp.marked(rp.bold(name))
            blocks.append(rp.details(summary, *inner))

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
        self, event: InlineQuery, quote: str, category: str = "", blocks=None, title=None
    ) -> None:
        bot = self.client.bot
        blocks = blocks if blocks is not None else await self._rich_blocks(quote, category=category)
        if title is None:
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
        with contextlib.suppress(Exception):
            self.logger.info(
                f"cb-help: client={'bot' if event._client is self.client.bot else 'app'} "
                f"user={getattr(getattr(event, 'from_user', None), 'id', None)} "
                f"data={event.data!r}"
            )
        act, val = pattern.match(event.data).groups()

        # Rich path: callback dari rich message (inline_message_id, event.message=None)
        if event._client is self.client.bot and getattr(
            event, "inline_message_id", None
        ):
            await event.answer()
            try:
                if act == "info":
                    await event.answer(
                        (
                            f"ℹ Selfbot v{__version__}\n"
                            f"Pyrogram {pyrogram.__version__} · "
                            f"Python {sys.version.split()[0]}\n"
                            f"{len(self.client.modules)} Modul · "
                            f"{len(self.ikbs)} Halaman"
                        ),
                        show_alert=True,
                    )
                    return
                if act == "mod":
                    # Detail modul polos: tanpa tombol apa pun
                    await self._navigate(
                        event, await self._mod_rich_blocks(val), f"help/mod/{val}"
                    )
                    return
                if act == "catpage":
                    quote = await self._get_quote()
                    await self._navigate(
                        event,
                        await self._blocks_category_index(quote, int(val)),
                        f"help/catpage/{int(val)}",
                    )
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
                        await self._rich_blocks(quote, category=val),
                        f"help/cat/{val}",
                    )
                    return
                page = int(val)
                quote = await self._get_quote()
                await self._navigate(
                    event, await self._rich_blocks(quote, page), f"help/page/{page}"
                )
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

    async def _mod_rich_blocks(self, name: str) -> list:
        mod = self.client.modules.get(name)
        if mod is None:
            for key, m in self.client.modules.items():
                if key.lower() == name.lower():
                    mod = m
                    break


        blocks = [
            # Foto header ala kartu /start TgMusicBot (file_id, biar lolos edit)
            await self._photo_block(),
            rp.heading(
                [rp.marked(rp.bold(mod.name if mod else name.title()))], size=2
            ),
        ]
        if mod:
            blocks.append(
                InputRichBlockPreformatted(
                    text=RichTextCode(text=str(mod.cmds)), language="bash"
                )
            )
            desc = mod.desc
            if isinstance(desc, dict):
                rows = [
                    [
                        RichBlockTableCell(text=RichTextCode(text=RichTextBold(str(k)))),
                        RichBlockTableCell(text=RichTextCode(text=str(v))),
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

    async def _navigate(self, event: CallbackQuery, blocks, query: str) -> None:
        """Edit inline langsung (di grup emoji turun unicode, bug #880 — disengaja)."""
        raw = await types.InputRichMessage(blocks=blocks).write(client=self.client.bot)
        await self._edit_inline_rich(event, raw, None)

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
            f"<code>Version\u00a0</code>\u00a0: <code>{__version__}</code>\n"
            f"<code>Pyrogram</code>\u00a0: <code>{pyrogram.__version__}</code>\n"
            f"<code>Python\u00a0\u00a0</code>\u00a0: <code>{sys.version.split()[0]}</code>\n"
            f"<code>Modules\u00a0</code>\u00a0: <code>{len(self.client.modules)}</code>"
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
