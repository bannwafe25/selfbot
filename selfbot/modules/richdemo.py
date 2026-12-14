import re

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler, reply
from selfbot.module import Module

pattern = re.compile(r"^richdemo$")


def _blocks():
    import richpyro as rp

    return [
        rp.heading([rp.bold("🌈 RICH PLAYGROUND")], size=2),
        rp.para([
            rp.italic("italic"), " ", rp.bold("bold"), " ",
            rp.underline("underline"), " ", rp.strike("strike"), " ",
            rp.spoiler("spoiler tersembunyi"), " ",
            rp.subscript("sub"), rp.superscript("sup"), " ",
            rp.code("inline code"), " ",
            rp.link("link", "https://t.me/telegram"),
        ]),
        rp.para([
            rp.hashtag("#richpyro"), " ",
            rp.mention("@telegram"), " ",
            rp.math_inline("E = mc^2"), " ",
            rp.datetime(0, "SHORT_DATE_TIME") if hasattr(rp, "datetime") else "",
        ]),
        rp.pull_quote([rp.italic("Pull quote: kutipan mencolok di tengah kartu.")]),
        rp.expandable_quote([rp.para("Expandable quote — klik buat buka. Isi bisa panjang.")]),
        rp.details(
            [rp.bold("Details"), " — collapsible section"],
            rp.para("Konten di dalam details, sembunyi sampai diklik."),
        ),
        rp.divider(),
        rp.heading([rp.bold("Math & List")], size=3),
        rp.math_block("x = (-b ± √(b² - 4ac)) / 2a"),
        rp.bullet_list([
            rp.list_item("Item pertama"),
            rp.list_item([rp.bold("Item kedua"), " — bisa bold"]),
            rp.list_item("Item ketiga"),
        ]),
        rp.divider(),
        rp.heading([rp.bold("Tabel")], size=3),
        rp.table(
            [
                [rp.table_cell([rp.bold("Fitur")], is_header=True, align="left"),
                 rp.table_cell([rp.bold("Status")], is_header=True, align="center")],
                [rp.table_cell("Heading", align="left"), rp.table_cell("✅", align="center")],
                [rp.table_cell("Details", align="left"), rp.table_cell("✅", align="center")],
                [rp.table_cell("Math", align="left"), rp.table_cell("✅", align="center")],
                [rp.table_cell("Spoiler", align="left"), rp.table_cell("✅", align="center")],
            ],
            striped=True,
        ),
        rp.divider(),
        rp.footer([rp.italic("Dibikin buat ngulik richpyro 🔬")]),
        rp.buttons(
            rp.url_btn(["🔗 Telegram"], "https://core.telegram.org"),
        ),
    ]


class Richdemo(Module):
    name = "Rich Playground"
    cmds = "richdemo"
    desc = {"?": "Tidak ada argumen", "e.g.": "richdemo"}

    @handler(filters.regex(pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        if getattr(event, "_from_rich", False):
            return
        ok = await self.send_rich_blocks(event, _blocks(), query_prefix="richdemo")
        if not ok:
            await self.respond(event, "❌ Rich gagal — lihat log.")

    @handler(filters.regex(pattern), 2)
    async def on_inline_query(self, event) -> None:
        await self.answer(event)
