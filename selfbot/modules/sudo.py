import asyncio
import contextlib
import html

from pyrogram.types import Message

from selfbot.listener import handler
from selfbot.module import Module


class Sudo(Module):
    name = "Sudo"
    cmds = "(via session app)"
    desc = {
        "Info": "Akun session app (assistant) bisa pake semua command selfbot.",
        "Cara": "Ketik command biasa dari akun premium di chat mana pun.",
    }

    @handler(None, 0)
    async def on_message_premium_out(self, event: Message) -> None:
        """Outgoing message dari akun premium → jalankan
        handler message_out milik module lain (bridge)."""
        text = getattr(event, "text", None) or getattr(event, "caption", None)
        if not text:
            return

        client = self.client
        for listener in list(client.listeners.get("message_out", [])):
            if listener.mod is self:
                continue
            if not listener.filters:
                continue
            try:
                ok = await listener.filters(event._client, event)
            except Exception:
                continue
            if ok:
                asyncio.create_task(self._run(listener, event))
                break

    async def _run(self, listener, event: Message) -> None:
        try:
            await listener.func(event)
        except Exception as e:
            self.logger.error(
                f"sudo bridge {listener.mod.__class__.__name__}: {e!r}"
            )
            with contextlib.suppress(Exception):
                await event.reply(
                    f"<b>Error:</b> <code>{html.escape(str(e)[:200])}</code>"
                )
