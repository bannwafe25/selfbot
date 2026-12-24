import contextlib
import datetime
import re

from pyrogram import filters
from pyrogram.errors import RPCError
from pyrogram.types import Message

from selfbot import listener
from selfbot.module import Module

pattern = re.compile(r"^id$|^id\s(@[a-zA-Z0-9_]{3,32}|-100\d{10}|\d{5,})$")


class Id(Module):
    name = "ID Lookup"
    cmds = "id {chat|user}?"
    desc = {
        "chat": "Chat ID / Username / kosong = chat saat ini",
        "e.g.": "id (reply ke pesan) · id @username · id -100xxx",
    }

    async def on_message_out(self, event: Message) -> None:
        # Guard ganda: regex filter pyrogram pakai finditer — pastikan
        # beneran diawali "id" sebelum proses, jangan ikut teks lain.
        if not pattern.match(event.text or ""):
            return
        with contextlib.suppress(Exception):
            await event.edit_text("<code>...</code>")
        now = datetime.datetime.now(datetime.UTC)

        target = None
        match = pattern.match(event.text)
        if match and match.group(1):
            target = match.group(1)
        elif event.reply_to_message:
            # Reply ke pesan orang -> ambil info user + chat itu
            r = event.reply_to_message.from_user or event.reply_to_message.sender_chat
            if r is not None:
                return await self._send_card(
                    event,
                    heading=f"ID — {getattr(r, 'first_name', '') or getattr(r, 'title', '')}",
                    rows=[
                        ("User ID", str(r.id)),
                        ("Username", f"@{r.username}" if getattr(r, "username", None) else "-"),
                        ("Chat ID", str(event.chat.id)),
                        ("Message ID", str(event.reply_to_message.id)),
                    ],
                    block_text=(
                        f"chat_id = {event.chat.id}\n"
                        f"user_id = {r.id}\n"
                        f"message_id = {event.reply_to_message.id}"
                    ),
                    now=now,
                )

        try:
            chat = await event._client.get_chat(target) if target else event.chat
        except RPCError as e:
            with contextlib.suppress(Exception):
                await event.edit_text(
                    self.fmtmsg(
                        e.__class__.__name__, e.MESSAGE.format(value=e.value),
                        self.fmtsec(now),
                    )
                )
            return

        rows = [
            ("Type", str(getattr(chat, "type", "?")).split(".")[-1]),
            ("Chat ID", str(chat.id)),
            ("Username", f"@{chat.username}" if chat.username else "-"),
        ]
        block_text = f"chat_id = {chat.id}"
        if getattr(chat, "invite_link", None):
            rows.append(("Invite", chat.invite_link[:40]))
            block_text += f"\ninvite = {chat.invite_link}"
        if getattr(chat, "linked_chat", None):
            rows.append(("Linked", str(chat.linked_chat.id)))
            block_text += f"\nlinked = {chat.linked_chat.id}"

        return await self._send_card(
            event, heading=f"ID — {chat.title or chat.first_name or chat.id}",
            rows=rows, block_text=block_text, now=now,
        )

    async def _send_card(self, event: Message, heading: str, rows: list,
                         block_text: str, now) -> None:
        """Kartu rich: heading + blok bash copyable + tabel + Tutup."""
        from selfbot import rp
        from pyrogram.enums import ButtonStyle

        from pyrogram.types.messages_and_media.rich_text import RichTextCode

        blocks = [
            rp.heading([rp.marked(rp.bold(heading))], size=2),
            # Blok bash monospace copyable — tinggal sentuh buat copy
            rp.preformatted(RichTextCode(text=block_text), language="bash"),
            rp.buttons(
                rp.btn("Tutup", callback_data=b"0", style=ButtonStyle.DANGER),
                align="center",
            ),
        ]
        if await self.rich_send(event, blocks, prefix="id"):
            return
        # Fallback HTML kalau rich gagal
        with contextlib.suppress(Exception):
            await event.edit_text(
                self.fmtmsg(
                    heading,
                    "\n".join(f"{k}: {v}" for k, v in rows),
                    self.fmtsec(now),
                )
            )
