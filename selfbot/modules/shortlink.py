import asyncio
import contextlib
import re

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler, reply
from selfbot.module import Module

# ULANGAN? tidak — ini modul baru: bypass shortlink (sumber: KaramelliS/shortlink-bypass, MIT)
from selfbot.vendor.shortlink.bypass import bypass, get_handler
from selfbot.vendor.shortlink import move2link

pattern = re.compile(r"^(?:bypass|unshort|sl)(?:\s+([\s\S]+))?$", re.IGNORECASE)

URL_RX = re.compile(r"https?://\S+", re.IGNORECASE)


class Shortlink(Module):
    name = "Bypass Shortlink"
    cmds = "bypass {url}"
    desc = {
        "{url}": "Link shortener (ay.live, cpmlink, linkvertise, adf.ly, "
                 "gplinks, bit.ly, tinyurl, dll — 1200+ domain).",
        "e.g.": "bypass https://ay.live/xxxx · atau reply pesan berisi link",
    }

    async def _resolve(self, url: str):
        """Jalanin resolver di thread (bypass() itu blocking: curl subprocess)."""
        loop = asyncio.get_running_loop()

        # move2link: Cloudflare challenge + 3 halaman tunggu -> pakai API siendu
        if move2link.is_supported(url):
            try:
                got = await loop.run_in_executor(None, move2link.resolve, url)
                if got:
                    return got, "move2link", "siendu"
            except Exception as e:
                self.logger.warning(f"shortlink move2link: {e!r}")

        handler_fn, htype = get_handler(url)
        result = await loop.run_in_executor(None, bypass, url)
        if result:
            return result, htype, getattr(handler_fn, "__name__", None)

        # terakhir: browser Camoufox (tembus Cloudflare yang bikin curl gagal)
        try:
            got = await loop.run_in_executor(None, move2link.resolve_fox, url)
            if got:
                return got, "fox", "camoufox"
        except Exception as e:
            self.logger.warning(f"shortlink fox: {e!r}")

        return result, htype, getattr(handler_fn, "__name__", None)

    async def _send_card(self, event: Message, url: str, result: str,
                         htype: str, hname: str | None) -> None:
        from selfbot import rp
        from pyrogram.enums import ButtonStyle

        try:
            from urllib.parse import urlparse

            src_host = urlparse(url).netloc or url
            dst_host = urlparse(result).netloc or result

            rows = [
                ["Domain", src_host[:48]],
                ["Metode", htype + (f" ({hname})" if hname else "")],
                ["Tujuan", dst_host[:48]],
            ]
            trows = [[
                rp.table_cell([rp.bold("Metrik")], is_header=True, align="left"),
                rp.table_cell([rp.bold("Detail")], is_header=True, align="center"),
            ]]
            for label, value in rows:
                trows.append([
                    rp.table_cell(label, align="left"),
                    rp.table_cell(value, align="center"),
                ])

            blocks = [
                rp.heading([rp.marked(rp.bold("Bypass Shortlink"))], size=2),
                rp.table(trows, bordered=True, striped=True, compact=False),
                rp.preformatted(result, language="text"),
                rp.buttons(
                    rp.url_btn("Buka", result, style=ButtonStyle.SUCCESS),
                    rp.btn("Tutup", callback_data=b"0", style=ButtonStyle.DANGER),
                    align="center",
                ),
            ]
            if await self.rich_send(event, blocks, prefix="shortlink"):
                return
        except Exception as e:
            self.logger.warning(f"shortlink rich: {e!r}")

        # Fallback HTML
        with contextlib.suppress(Exception):
            await event.edit_text(
                self.fmtmsg(
                    "Bypass Shortlink",
                    {"Domain": url, "Tujuan": result},
                ),
                disable_web_page_preview=True,
            )

    @handler(filters.regex(pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        text = (event.text or "").strip()
        m = pattern.match(text)
        query = (m.group(1) or "").strip() if m else ""
        if not query and event.reply_to_message:
            query = (
                event.reply_to_message.text
                or event.reply_to_message.caption
                or ""
            ).strip()

        um = URL_RX.search(query)
        if not um:
            await self.respond(event, "<code>Usage: bypass {url}</code>")
            return
        url = um.group(0).strip()

        await self.respond(event, "<code>Resolving...</code>")

        try:
            result, htype, hname = await asyncio.wait_for(self._resolve(url), 140)
        except asyncio.TimeoutError:
            with contextlib.suppress(Exception):
                await event.edit_text(
                    self.fmtmsg("Timeout", "Resolver gak selesai dalam 140 detik (move2link butuh ~45 detik).")
                )
            return
        except Exception as e:
            self.logger.warning(f"shortlink resolve: {e!r}")
            with contextlib.suppress(Exception):
                await event.edit_text(
                    self.fmtmsg("Gagal", f"{type(e).__name__}: {e}"[:200])
                )
            return

        if not result or result.rstrip("/") == url.rstrip("/"):
            with contextlib.suppress(Exception):
                await event.edit_text(
                    self.fmtmsg(
                        "Gak kebuka",
                        {"Domain": url, "Metode": htype},
                        "Shortener ini gak didukung / dilindungi Cloudflare.",
                    )
                )
            return

        await self._send_card(event, url, result, htype, hname)
