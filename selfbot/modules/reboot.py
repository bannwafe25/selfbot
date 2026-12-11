import asyncio
import contextlib
import datetime
import re

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler, reply
from selfbot.module import Module

reboot_pattern = re.compile(r"^reboot$", re.IGNORECASE)


async def _reboot_cb_filter(_, __, event) -> bool:
    """Callback tombol reboot (keyboard biasa maupun rich)."""
    from pyrogram.types import CallbackQuery

    if not isinstance(event, CallbackQuery):
        return False
    data = event.data if isinstance(event.data, str) else (event.data or b"").decode()
    return data in ("reboot:yes", "reboot:no")


def _uptime_str() -> str:
    try:
        with open("/proc/uptime") as f:
            secs = int(float(f.read().split()[0]))
        d, rem = divmod(secs, 86400)
        h, rem = divmod(rem, 3600)
        m = rem // 60
        return f"{d}h {h}j {m}m" if d else f"{h}j {m}m"
    except Exception:
        return "-"


class Reboot(Module):
    name = "Reboot Server"
    cmds = "reboot"
    desc = {
        "reboot": "Restart VPS — konfirmasi dulu, service nyala otomatis abis boot.",
    }

    @handler(filters.regex(reboot_pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        kb = self.ikm(
            [
                ("Batal", "data", b"reboot:no", "B"),
                ("Reboot", "data", b"reboot:yes", "D"),
            ]
        )
        await self.respond(
            event,
            (
                "<b>⚠️ Reboot server?</b>\n\n"
                f"<blockquote>Uptime: <code>{_uptime_str()}</code>\n"
                "Semua service (selfbot, cloudflared, dll) mati sesaat "
                "lalu nyala otomatis abis boot.</blockquote>"
            ),
            reply_markup=kb,
        )

    @handler(_reboot_cb_filter, 1)
    async def on_cb(self, event) -> None:
        from pyrogram.types import CallbackQuery

        if not isinstance(event, CallbackQuery):
            return
        data = event.data if isinstance(event.data, str) else (event.data or b"").decode()

        if data == "reboot:no":
            await event.answer("Dibatalkan")
            with contextlib.suppress(Exception):
                if event.message is not None:
                    await event.message.delete()
            return

        await event.answer("Rebooting...")
        target = event.message
        if target is not None:
            with contextlib.suppress(Exception):
                await target.edit("<b>🔄 Rebooting server...</b>")
        await asyncio.sleep(1)
        proc = await asyncio.create_subprocess_exec(
            "systemctl", "reboot",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            err = (stderr or b"").decode(errors="ignore").strip()
            await self.respond(
                target,
                f"<b>Reboot gagal</b>\n\n<code>{err[:300]}</code>",
            )
