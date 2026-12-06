import asyncio
import html
import re

from pyrogram import filters
from pyrogram.enums import ChatType
from pyrogram.types import Message

from selfbot.listener import handler, reply
from selfbot.module import Module

pattern = re.compile(r"^(?:sudo)(?:\s+(add|del|remove|list|on|off)(?:\s+(.+))?)?$", re.IGNORECASE)


class Sudo(Module):
    name = "Sudo"
    cmds = "sudo add/del/list"
    desc = {
        "add": "Tambah user (reply / id / username) jadi sudo.",
        "del": "Hapus user dari sudo.",
        "list": "Lihat daftar sudo.",
        "Info": "Sudo user bisa pake semua command selfbot dari chat-nya.",
    }

    _COLL = "sudo_users"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._ids: set[int] | None = None

    async def _load(self) -> set[int]:
        if self._ids is None:
            doc = await self.client.db.kv_store.find_one({"_id": self._COLL})
            self._ids = set(doc.get("value", [])) if doc else set()
        return self._ids

    async def _save(self, ids: set[int]) -> None:
        await self.client.db.kv_store.update_one(
            {"_id": self._COLL},
            {"$set": {"value": list(ids)}},
            upsert=True,
        )

    # ── Management (own outgoing) ────────────────────────────────────────────
    @handler(filters.regex(pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        m = pattern.match(event.text or "")
        if not m:
            return
        act, arg = m.groups()

        if act == "list":
            ids = await self._load()
            if not ids:
                await self.respond(event, "<b>Sudo:</b> kosong.")
                return
            lines = []
            for uid in sorted(ids):
                with_respect = ""
                try:
                    u = await event._client.get_users(uid)
                    with_respect = f" — {html.escape(u.first_name or '')}"
                except Exception:
                    pass
                lines.append(f"  <code>{uid}</code>{with_respect}")
            await self.respond(event, "<b>Daftar Sudo</b>\n" + "\n".join(lines))
            return

        ids = await self._load()
        target = None
        if event.reply_to_message and event.reply_to_message.from_user:
            target = event.reply_to_message.from_user.id
        elif arg:
            arg = arg.strip()
            if arg.isdigit():
                target = int(arg)
            else:
                try:
                    u = await event._client.get_users(arg.lstrip("@"))
                    target = u.id
                except Exception:
                    await self.respond(event, f"<b>User <code>{html.escape(arg)}</code> gak ketemu.</b>")
                    return

        if target is None:
            await self.respond(event, "<b>Pemakaian:</b> <code>sudo add/del (reply/id/username)</code>")
            return

        if act == "add":
            if target in ids:
                await self.respond(event, f"<code>{target}</code> udah jadi sudo.")
                return
            ids.add(target)
            await self._save(ids)
            await self.respond(event, f"✅ <code>{target}</code> sekarang sudo ({len(ids)} user).")
        elif act in ("del", "remove"):
            if target not in ids:
                await self.respond(event, f"<code>{target}</code> gak ada di daftar sudo.")
                return
            ids.remove(target)
            await self._save(ids)
            await self.respond(event, f"✅ <code>{target}</code> dihapus dari sudo.")

    # ── Bridge: sudo user's message → emulate outgoing handler ──────────────
    @handler(filters.create(lambda _, __, e: bool(
        getattr(e, "text", None)
        and getattr(e, "chat", None) is not None
        and e.chat.type == ChatType.PRIVATE
    )), 0)
    async def on_message_in(self, event: Message) -> None:
        ids = await self._load()
        if not ids or event.from_user is None or event.from_user.id not in ids:
            return

        text = event.text or ""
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
            self.logger.error(f"sudo bridge {listener.mod.__class__.__name__}: {e!r}")
            with __import__("contextlib").suppress(Exception):
                await self.respond(event, f"<b>Error:</b> <code>{html.escape(str(e)[:200])}</code>")
