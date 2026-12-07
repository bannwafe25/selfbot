import asyncio
import contextlib
import html
import random
import re
import sys

import pyrogram
from pyrogram import filters
from pyrogram.raw import functions as rawfn
from pyrogram.raw.types import (
    InputBotInlineMessageRichMessage,
    InputBotInlineResult,
)
from pyrogram.types import (
    CallbackQuery,
    InlineQuery,
    InputRichMessage,
    Message,
    RichMessageButton,
)

from selfbot import __version__
from selfbot.listener import handler, reply
from selfbot.module import Module
from selfbot.apis import FERDEV_ANIMEQUOTE, FERDEV_APIKEY

pattern = re.compile(r"^help/?(mod|info|page|cat|catpage)?(?:/([\w\-]+))?$")

# Fallback emoji standar per kategori (dipakai kalau ID custom gak ada)
CAT_FALLBACK = {
    "Admin": "⚠️", "Chat": "💬", "Unduhan": "📂", "Kreatif": "🎵",
    "Anime": "👀", "Info": "⏰", "Riset & Pencarian": "🔍",
    "Sistem": "⌨", "Help": "✅", "Lainnya": "📎",
}


class Help(Module):
    name = "Selfbot Help"
    cmds = "help(/{name})?"
    desc = {"name": "String", "?": "Optional", "e.g.": "help/debug"}
    mods, maps, ikbs = {}, {}, []

    # Kategori per modul (key = nama file modul, lowercase)
    CATEGORY = {
        "admintool": ("", "Admin"), "qris": ("", "Admin"), "purge": ("", "Admin"),
        "delete": ("", "Admin"), "pmbl": ("", "Admin"),
        "broadcast": ("", "Chat"), "notes": ("", "Chat"), "quotly": ("", "Chat"),
        "genai": ("", "Chat"),
        "toss": ("", "Unduhan"), "scrapr": ("", "Unduhan"), "ytmp3": ("", "Unduhan"),
        "upload": ("", "Unduhan"),
        "sticker": ("", "Kreatif"), "brat": ("", "Kreatif"),
        "ppcouple": ("", "Kreatif"), "screenshot": ("", "Kreatif"),
        "animepic": ("", "Anime"), "animequote": ("", "Anime"), "aniquotes": ("", "Anime"),
        "alive": ("", "Info"), "info": ("", "Info"), "ping": ("", "Info"),
        "sysinfo": ("", "Info"), "speedtest": ("", "Info"),
        "pinsearch": ("", "Riset & Pencarian"),
        "debug": ("", "Sistem"), "restart": ("", "Sistem"), "terminal": ("", "Sistem"),
        "sendmod": ("", "Sistem"),
        "call": ("", "Help"), "sgb": ("", "Help"), "music": ("", "Help"),
        "tts": ("", "Help"), "help": ("", "Help"),
    }

    # Kategori -> key emoji custom (selfbot/emo_prem.py, pack zp_help_emo)
    CAT_ICON = {
        "Admin": "emo_warn", "Chat": "emo_msg", "Unduhan": "emo_down",
        "Kreatif": "emo_klip", "Anime": "emo_robot", "Info": "emo_uptime",
        "Riset & Pencarian": "emo_net", "Sistem": "emo_proses", "Help": "emo_sukses",
    }

    # ── Emoji helpers ─────────────────────────────────────────────────────

    def _ce(self, key: str, fallback: str):
        """RichText custom emoji + fallback standar."""
        import richpyro as rp
        from selfbot.emo_prem import CUSTOM_EMOJI_IDS

        cid = CUSTOM_EMOJI_IDS.get(key)
        return rp.custom_emoji(str(cid), fallback) if cid else fallback

    def _cat_emoji(self, cat_name: str) -> list:
        """List [RichTextCustomEmoji] kategori (list kosong kalau gak ada)."""
        import richpyro as rp
        from selfbot.emo_prem import CUSTOM_EMOJI_IDS

        cid = CUSTOM_EMOJI_IDS.get(self.CAT_ICON.get(cat_name, ""))
        fb = CAT_FALLBACK.get(cat_name, "📎")
        return [rp.custom_emoji(str(cid), fb)] if cid else []

    def _mod_cat_emoji(self, mod_name: str) -> list:
        cat = self.CATEGORY.get(mod_name, ("", "Lainnya"))[1]
        return self._cat_emoji(cat)

    # ── Data helpers ──────────────────────────────────────────────────────

    def _cat(self, key: str) -> tuple:
        icon, cname = self.CATEGORY.get(key, ("", "Lainnya"))
        return (icon, cname)

    def _group_by_category(self) -> dict:
        groups: dict = {}
        for mod in self.client.modules.values():
            icon, cname = self._cat(mod.__class__.__name__.lower())
            if cname not in groups:
                groups[cname] = (icon, [])
            groups[cname][1].append(mod)
        return groups

    def _cat_key(self, cname: str) -> str:
        return cname.lower().replace(" ", "-").replace("&", "")

    # ── Lifecycle ─────────────────────────────────────────────────────────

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

    # ── Entry: .help / .help/<mod> ────────────────────────────────────────

    @handler(filters.regex(pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        _, res = await asyncio.gather(
            self.respond(event, "<code>...</code>"),
            event._client.get_inline_bot_results(
                self.client.bot.me.id, event.content
            ),
        )
        await asyncio.gather(
            event.reply_inline_bot_result(res.query_id, res.results[0].id),
            event.delete(),
        )

    @handler(filters.regex(pattern), 2)
    async def on_inline_query(self, event: InlineQuery) -> None:
        parts = event.query.split("/")

        # help/page/<n> -> index halaman n
        if len(parts) == 3 and parts[1] == "page":
            quote = await self._get_quote()
            try:
                await self._answer_menu(event, quote, page=int(parts[2]))
            except Exception as e:
                self.logger.warning(f"help page rich failed: {e!r}")
            return

        # help/cat/<kategori> -> halaman kategori
        if len(parts) == 3 and parts[1] == "cat":
            quote = await self._get_quote()
            try:
                await self._answer_category(event, quote, parts[2].strip().lower())
            except Exception as e:
                self.logger.warning(f"help cat rich failed: {e!r}")
            return

        # help/mod/<nama> -> detail modul
        if len(parts) == 3 and parts[1] == "mod":
            try:
                await self._answer_module(event, parts[2].strip().lower())
            except Exception as e:
                self.logger.warning(f"help mod rich failed: {e!r}")
            return

        # help/info -> kartu info
        if len(parts) == 2 and parts[1] == "info":
            try:
                await self._answer_info(event)
            except Exception as e:
                self.logger.warning(f"help info rich failed: {e!r}")
            return

        # help / help/<nama_modul legacy html>
        if len(parts) == 2 and parts[1] and parts[1] != "cat":
            name = parts[1].strip().lower()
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
                ),
            )
            return

        # Menu utama
        quote = await self._get_quote()
        try:
            await self._answer_menu(event, quote)
        except Exception as e:
            import traceback as _tb
            self.logger.warning(f"help rich inline failed: {e!r}\n{_tb.format_exc()}")
        header = self._build_header(quote)
        await self.answer(event, self.ikm(self.build()), header)

    # ── Kartu: MENU UTAMA ─────────────────────────────────────────────────

    def _blocks_menu(self, quote: str, page: int = 0) -> list:
        import richpyro as rp
        from pyrogram.enums import ButtonStyle as _BS

        groups = self._group_by_category()
        ordered = sorted(groups.items(), key=lambda kv: kv[0].lower())
        total_mods = sum(len(v[1]) for _, v in ordered)

        me = self.client.app.me
        trows = [
            [
                rp.table_cell([self._ce("emo_net", "🔍"), " ", rp.bold("Detail")], is_header=True, align="center"),
                rp.table_cell([self._ce("emo_klip", "📂"), " ", rp.bold("Informasi")], is_header=True, align="center"),
            ],
            [rp.table_cell([self._ce("emo_profil", "👤"), " Pengguna"], align="left"),
             rp.table_cell(me.first_name or str(me.id), align="center")],
            [rp.table_cell([self._ce("emo_owner", "💎"), " Paket"], align="left"),
             rp.table_cell(rp.bold("Selfbot"), align="center")],
            [rp.table_cell([self._ce("emo_proses", "✏️"), " Prefix"], align="left"),
             rp.table_cell("Tanpa prefix", align="center")],
            [rp.table_cell([self._ce("emo_speed", "📊"), " Total Plugin"], align="left"),
             rp.table_cell(str(total_mods), align="center")],
            [rp.table_cell([self._ce("emo_uptime", "⌛"), " Kategori"], align="left"),
             rp.table_cell(str(len(ordered)), align="center")],
        ]

        blocks = [
            rp.heading([self._ce("emo_robot", "🤖"), " ", rp.bold("Menu Bantuan Selfbot")], size=1),
            rp.divider(),
            rp.table(trows, bordered=True, striped=True, compact=False),
            rp.details(
                [self._ce("emo_msg", "💬"), " ", rp.bold("Silakan pilih kategori di bawah ini:")],
                rp.para(rp.italic(f"{len(ordered)} kategori · {total_mods} modul")),
            ),
        ]

        btns = []
        for cname, (_, mods) in ordered:
            btns.append(
                rp.btn(
                    self._cat_emoji(cname) + [f" {cname} {len(mods)}"],
                    callback_data=f"help/cat/{self._cat_key(cname)}".encode(),
                    style=_BS.PRIMARY,
                )
            )
        for i in range(0, len(btns), 3):
            blocks.append(rp.buttons(*btns[i : i + 3], align="center"))

        blocks.append(
            rp.buttons(
                rp.btn("Tutup", callback_data=b"0", style=rp.Style.DANGER),
                RichMessageButton(
                    text="Channel",
                    style=rp.Style.SUCCESS,
                    url="https://t.me/wass4pbruh",
                ),
                align="center",
            )
        )
        if quote:
            blocks.append(rp.para(rp.spoiler(re.sub(r"<[^>]+>", "", quote))))
        return blocks

    # ── Kartu: KATEGORI ───────────────────────────────────────────────────

    def _blocks_category(self, quote: str, category: str) -> list:
        import richpyro as rp
        from pyrogram.enums import ButtonStyle as _BS

        groups = self._group_by_category()
        target, cname_real = None, category.title()
        for cname, (_, mods) in groups.items():
            if self._cat_key(cname) == category:
                target, cname_real = mods, cname
                break
        if target is None:
            target = []

        me = self.client.app.me
        trows = [
            [
                rp.table_cell([self._ce("emo_proses", "⌨"), " ", rp.bold("Modul")], is_header=True, align="center"),
                rp.table_cell([self._ce("emo_net", "🔍"), " ", rp.bold("Informasi")], is_header=True, align="center"),
            ],
            [rp.table_cell([self._ce("emo_profil", "👤"), " Pengguna"], align="left"),
             rp.table_cell(me.first_name or str(me.id), align="center")],
            [rp.table_cell([self._ce("emo_owner", "💎"), " Paket"], align="left"),
             rp.table_cell(rp.bold("Selfbot"), align="center")],
            [rp.table_cell([self._ce("emo_proses", "✏️"), " Prefix"], align="left"),
             rp.table_cell("Tanpa prefix", align="center")],
            [rp.table_cell([self._ce("emo_speed", "📊"), " Total Modul"], align="left"),
             rp.table_cell(str(len(target)), align="center")],
        ]

        blocks = [
            rp.heading(
                self._cat_emoji(cname_real) + [" ", rp.bold(f"KATEGORI: {cname_real}")],
                size=1,
            ),
            rp.divider(),
            rp.table(trows, bordered=True, striped=True, compact=False),
            rp.details(
                [self._ce("emo_msg", "💬"), " ", rp.bold("Silakan pilih modul di bawah ini:")],
                rp.para(rp.italic(f"{cname_real} · {len(target)} modul")),
            ),
        ]

        btns = []
        for mod in sorted(target, key=lambda x: str(x.name)):
            name = mod.name or "?"
            short = mod.__class__.__name__.lower()
            if len(name) > 40:
                name = name[:39] + "…"
            btns.append(
                rp.btn(
                    self._mod_cat_emoji(short) + [f" {name}"],
                    callback_data=f"help/mod/{short}".encode(),
                    style=_BS.PRIMARY,
                )
            )
        for i in range(0, len(btns), 2):
            blocks.append(rp.buttons(*btns[i : i + 2], align="center"))

        blocks.append(
            rp.buttons(
                rp.btn(
                    [self._ce("emo_up", "«"), " Kembali"],
                    callback_data=b"help/catpage/0",
                    style=rp.Style.SUCCESS,
                ),
                rp.btn(
                    [self._ce("emo_gagal", "❌"), " Tutup"],
                    callback_data=b"0",
                    style=rp.Style.DANGER,
                ),
                align="center",
            )
        )
        if quote:
            blocks.append(rp.para(rp.spoiler(re.sub(r"<[^>]+>", "", quote))))
        return blocks

    # ── Kartu: DETAIL MODUL ───────────────────────────────────────────────

    def _blocks_module(self, name: str) -> list:
        import richpyro as rp

        mod = self.client.modules.get(name)
        if mod is None:
            for key, m in self.client.modules.items():
                if key.lower() == name.lower():
                    mod = m
                    break
        mod_name = name if mod else name.lower()

        trows = [[
            rp.table_cell([self._ce("emo_proses", "⌨"), " ", rp.bold("Perintah")], is_header=True, align="left"),
            rp.table_cell([self._ce("emo_net", "📋"), " ", rp.bold("Keterangan")], is_header=True, align="left"),
        ]]
        if mod:
            desc = mod.desc
            if isinstance(desc, dict):
                for k, v in desc.items():
                    trows.append([
                        rp.table_cell(rp.bold(str(k)), align="left"),
                        rp.table_cell(str(v), align="left"),
                    ])
            elif desc:
                trows.append([
                    rp.table_cell(rp.bold(mod.cmds or "-"), align="left"),
                    rp.table_cell(str(desc), align="left"),
                ])
            else:
                trows.append([
                    rp.table_cell(rp.bold(mod.cmds or "-"), align="left"),
                    rp.table_cell("-", align="left"),
                ])

        blocks = [
            rp.details(
                self._mod_cat_emoji(mod_name)
                + [rp.bold(mod.name if mod else name.title())],
            ),
            rp.table(trows, bordered=True, striped=True, compact=False),
            rp.para([self._ce("emo_robot", "🤖"), " zp Selfbot By @zpselfbot"]),
            rp.buttons(
                rp.btn(
                    [self._ce("emo_up", "«"), " Kembali"],
                    callback_data=b"help/catpage/0",
                    style=rp.Style.SUCCESS,
                ),
                rp.btn(
                    [self._ce("emo_gagal", "❌"), " Tutup"],
                    callback_data=b"0",
                    style=rp.Style.DANGER,
                ),
                align="center",
            ),
        ]
        return blocks

    # ── Kartu: INFO ───────────────────────────────────────────────────────

    def _blocks_info(self) -> list:
        import richpyro as rp

        return [
            rp.heading([self._ce("emo_profil", "ℹ️"), " ", rp.bold(f"Selfbot v{__version__}")], size=1),
            rp.divider(),
            rp.table(
                [
                    [rp.table_cell(rp.bold("Pyrogram"), align="left"),
                     rp.table_cell(pyrogram.__version__, align="center")],
                    [rp.table_cell(rp.bold("Python"), align="left"),
                     rp.table_cell(sys.version.split()[0], align="center")],
                    [rp.table_cell(rp.bold("Modul"), align="left"),
                     rp.table_cell(str(len(self.client.modules)), align="center")],
                ],
                bordered=True, striped=True, compact=False,
            ),
            rp.buttons(
                rp.btn(
                    [self._ce("emo_up", "«"), " Kembali"],
                    callback_data=b"help/catpage/0",
                    style=rp.Style.SUCCESS,
                ),
                align="center",
            ),
        ]

    # ── Jawab inline query ────────────────────────────────────────────────

    async def _send_result(
        self, event: InlineQuery, blocks: list, title: str
    ) -> None:
        bot = self.client.bot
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

    async def _answer_menu(self, event: InlineQuery, quote: str, page: int = 0) -> None:
        await self._send_result(event, self._blocks_menu(quote, page), "Menu Bantuan Selfbot")

    async def _answer_category(self, event: InlineQuery, quote: str, category: str) -> None:
        await self._send_result(event, self._blocks_category(quote, category), f"Bantuan: {category.title()}")

    async def _answer_module(self, event: InlineQuery, name: str) -> None:
        await self._send_result(event, self._blocks_module(name), f"Modul: {name}")

    async def _answer_info(self, event: InlineQuery) -> None:
        await self._send_result(event, self._blocks_info(), "Info Selfbot")

    # ── Navigasi (callback) ───────────────────────────────────────────────

    async def _is_private_chat(self, event: CallbackQuery) -> bool:
        """True kalau kartu inline-nya ada di chat pribadi.

        Edit inline message hanya mempertahankan custom emoji di chat
        pribadi (bug Telegram: di grup emoji di-downgrade ke unicode,
        lihat tdlib/telegram-bot-api#880).
        """
        try:
            cid, mid = self.ids(event.inline_message_id)
            app = self.client.app
            if app is None:
                return False
            msgs = await app.get_messages(cid, mid)
            if msgs and getattr(msgs.chat, "type", None) is not None:
                return str(msgs.chat.type).endswith("PRIVATE") or msgs.chat.type == 1
        except Exception:
            pass
        return False

    async def _navigate_query(self, event: CallbackQuery, query: str) -> None:
        """Navigasi dgn query inline: edit (private) / resend+delete (grup)."""
        if await self._is_private_chat(event):
            if query == "help/info":
                blocks = self._blocks_info()
            elif query.startswith("help/cat/"):
                cat = query.split("/", 2)[2]
                blocks = self._blocks_category(await self._get_quote(), cat)
            elif query.startswith("help/mod/"):
                blocks = self._blocks_module(query.split("/", 2)[2])
            else:
                blocks = self._blocks_menu(await self._get_quote())
            rich_raw = await InputRichMessage(blocks=blocks).write(client=self.client.bot)
            await self._edit_inline_rich(event, rich_raw, None)
        else:
            await self._resend_inline(event, query)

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
                    await self._navigate_query(event, "help/info")
                elif act == "mod":
                    await self._navigate_query(event, f"help/mod/{val}")
                elif act == "cat" and val != "back":
                    await self._navigate_query(event, f"help/cat/{val}")
                elif act in ("cat", "catpage"):
                    await self._navigate_query(event, "help")
                elif act == "page":
                    await self._navigate_query(event, f"help/page/{val}")
                return
            except Exception as e:
                with contextlib.suppress(Exception):
                    self.logger.warning(f"help rich callback failed: {e!r}")
            return

        # Jalur legacy (markup keyboard biasa)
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

    # ── Transport ─────────────────────────────────────────────────────────

    async def _resend_inline(self, event: CallbackQuery, query: str) -> None:
        """Kirim kartu BARU via inline + hapus pesan lama (jalur grup)."""
        app = self.client.app
        if app is None:
            raise RuntimeError("app client tidak tersedia")
        bot_id = self.client.bot.me.id
        res = await app.get_inline_bot_results(bot_id, query)
        if not res.results:
            raise RuntimeError(f"inline results kosong utk query={query!r}")
        cid, mid = self.ids(event.inline_message_id)
        await app.send_inline_bot_result(cid, res.query_id, res.results[0].id)
        await app.delete_messages(cid, mid)

    async def _edit_inline_rich(self, event: CallbackQuery, rich, markup=None) -> None:
        from pyrogram.utils import unpack_inline_message_id

        inline_id = unpack_inline_message_id(event.inline_message_id)
        markup_raw = await markup.write(self.client.bot) if markup else None
        await self.client.bot.invoke(
            rawfn.messages.EditInlineBotMessage(
                id=inline_id,
                rich_message=rich,
                reply_markup=markup_raw,
            )
        )

    # ── Legacy HTML (fallback & jalur lama) ───────────────────────────────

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
        from selfbot.emo_prem import CUSTOM_EMOJI_IDS

        idx = max(0, min(page, len(self.ikbs) - 1))
        ikb = self.ikbs[idx][:]
        ikb.append([("ℹInfo", "data", b"help/info", "B", str(CUSTOM_EMOJI_IDS["emo_net"]))])
        nav = []
        if idx > 0:
            nav.append((f"« ({idx})", "data", f"help/page/{idx - 1}".encode(), "G", str(CUSTOM_EMOJI_IDS["emo_up"])))

        nav.append(("Tutup", "data", b"0", "R", str(CUSTOM_EMOJI_IDS["emo_gagal"])))
        if idx < len(self.ikbs) - 1:
            nav.append((f"({idx + 2}) »", "data", f"help/page/{idx + 1}".encode(), "G", str(CUSTOM_EMOJI_IDS["emo_down"])))

        ikb.append(nav)
        return ikb
