import asyncio
import datetime
import re

from pyrogram import filters
from pyrogram.errors import ChannelPrivate, PeerIdInvalid, RPCError
from pyrogram.types import Message
from pyrogram.utils import get_channel_id

from selfbot import listener
from selfbot.module import Module

load = True
try:
    from pytgcalls import PyTgCalls
    from pytgcalls.pytgcalls_session import PyTgCallsSession
    from pytgcalls.types import GroupCallConfig
except Exception:
    load = False
else:
    PyTgCallsSession.notice_displayed = True

pattern = re.compile(
    r"^call(?:\s-(start|end|join|leave))"
    r"(?:\s(@?[a-zA-Z][a-zA-Z0-9_]{2,31}[a-zA-Z0-9]|-100[1-9]\d{9}|[1-9]\d{1,9}))?"
    r"(?:\s-as\s(@?[a-zA-Z][a-zA-Z0-9_]{1,31}[a-zA-Z0-9]))?"
    r"(?:\s(-mute))?(?:\s-t\s(.+))?$"
)


class Call(Module):
    name = "Group Call"
    cmds = "call -{action} {chat}? (-as {peer})? (-mute)? (-t {title})?"
    desc = {
        "action": "(join|leave|start|end)",
        "chat": "Chat ID or Username",
        "peer": "Username",
        "title": "String",
        "?": "Optional",
        "e.g.": "call -join @durov -mute",
    }

    async def on_loading(self) -> None:
        if not load:
            self.client.unload(self)
            return

    async def _ensure_call(self):
        """Inisialisasi PyTgCalls sekali, on-demand (lazy)."""
        if getattr(self.client, "call", None) is None:
            call = PyTgCalls(self.client.app)
            await call.start()
            self.client.call = call
        return self.client.call

    async def _rich_final(self, event: Message, title: str, extra: dict,
                          dur: float, chat_label: str = "-", chat_id=None):
        """Hasil call sebagai kartu rich (tabel + Tutup), pola module lama."""
        from selfbot import rp
        from pyrogram.enums import ButtonStyle

        is_leave = title.lower().startswith("left") or title.lower().startswith("ended")
        trows = [
            [rp.table_cell([rp.bold("Metrik")], is_header=True, align="left"),
             rp.table_cell([rp.bold("Detail Hasil")], is_header=True, align="center")],
            [rp.table_cell([" Chat"], align="left"),
             rp.table_cell(chat_label, align="center")],
        ]
        for k, v in extra.items():
            # Chat ID / ID Chat duplikat dengan baris "Chat" di atas
            if k in ("Chat ID", "ID Chat"):
                continue
            trows.append([
                rp.table_cell([rp.bold(k)], align="left"),
                rp.table_cell(str(v), align="center"),
            ])
        trows.append([
            rp.table_cell([" Waktu Proses"], align="left"),
            rp.table_cell(f"{dur:.2f}s", align="center"),
        ])
        blocks = [
            rp.heading([rp.marked(rp.bold(title))], size=2),
            rp.table(trows, bordered=True, striped=True, compact=False),
            rp.buttons(
                rp.btn("Tutup", callback_data=b"0", style=ButtonStyle.DANGER)
            ),
        ]
        if await self.rich_send(event, blocks, prefix="call"):
            return
        lines = [f"{k}: {v}" for k, v in extra.items()]
        await event.edit_text(
            self.fmtmsg(title, "\n".join(lines), self.fmtsec(
                datetime.datetime.now(datetime.UTC)))
        )

    @listener.handler(filters.regex(pattern) & ~listener.reply, 1)
    async def on_message_out(self, event: Message) -> None:
        await self._ensure_call()
        await event.edit_text("<code>...</code>")
        now, (action, chat_id, join_as, mute, title) = (
            datetime.datetime.now(datetime.UTC),
            pattern.match(event.text).groups(),
        )
        self.logger.info(f"call: action={action} chat={chat_id} as={join_as}")
        if not chat_id:
            chat_id = event.chat.id
        else:
            try:
                chat = await event._client.get_chat(chat_id, False)
            except RPCError as e:
                await event.edit_text(
                    self.fmtmsg(
                        e.__class__.__name__,
                        e.MESSAGE.format(value=e.value),
                        self.fmtsec(now),
                    )
                )
                return
            else:
                chat_id = chat.id
                chat_obj = chat

        if chat_obj is None:
            chat_obj = event.chat
        chat_obj = None
        func, kwargs, text = None, {"chat_id": chat_id}, {"data": {"Chat ID": chat_id}}
        if action == "join":
            func = self.client.call.play
            text["head"] = "Joined Call"
            if join_as:
                try:
                    peer = await event._client.resolve_peer(join_as)
                except RPCError as e:
                    await event.edit_text(
                        self.fmtmsg(
                            e.__class__.__name__,
                            e.MESSAGE.format(value=e.value),
                            self.fmtsec(now),
                        )
                    )
                    return
                else:
                    join_as = get_channel_id(peer.channel_id)
                    text["data"]["Join as"] = join_as
                    kwargs["config"] = GroupCallConfig(join_as=peer)

            text["data"]["Mute"] = bool(mute)
        elif action == "start":
            # kurigram gak punya create_video_chat — raw phone.CreateGroupCall
            async def _start_vc(chat_id, _title=None):
                from pyrogram.raw import functions as rawfn
                from pyrogram.raw import types as rawty
                from random import randint
                # resolve_peer bisa salah tebak jadi peer user ->
                # PhoneNotOccupied. Susun InputPeerChannel manual dari
                # chat yang sudah di-resolve di atas.
                peer = rawty.InputPeerChannel(
                    channel_id=get_channel_id(chat_obj.id),
                    access_hash=chat_obj.access_hash,
                )
                await event._client.invoke(rawfn.phone.CreateGroupCall(
                    peer=peer, random_id=randint(0, 2**31 - 1),
                    title=_title,
                ))
            func = _start_vc
            text["head"] = "Started Call"
            if title:
                kwargs["_title"] = title
                text["data"]["Title"] = title
        elif action == "end":
            async def _end_vc(chat_id):
                from pyrogram.raw import functions as rawfn
                from pyrogram.raw import types as rawty
                peer = rawty.InputPeerChannel(
                    channel_id=get_channel_id(chat_obj.id),
                    access_hash=chat_obj.access_hash,
                )
                full = await event._client.invoke(
                    rawfn.channels.GetFullChannel(channel=peer)
                )
                call = full.full_chat.call
                if call is None:
                    raise ValueError("Tidak ada VC aktif di chat ini")
                await event._client.invoke(rawfn.phone.DiscardGroupCall(
                    call=rawty.InputGroupCall(
                        id=call.id, access_hash=call.access_hash
                    )
                ))
            func = _end_vc
            text["head"] = "Ended Call"
        else:  # leave
            func = self.client.call.leave_call
            text["head"] = "Left Call"

        t0 = datetime.datetime.now(datetime.UTC)
        try:
            await func(**kwargs)
        except RPCError as e:
            await event.edit_text(
                self.fmtmsg(
                    e.__class__.__name__, e.MESSAGE.format(value=e.value),
                    self.fmtsec(now),
                )
            )
        else:
            if action == "join":
                if mute:
                    await self.client.call.mute(chat_id)
                else:
                    await self.client.call.unmute(chat_id)

                col = self.client.db["call_chats"]
                await col.update_one(
                    {"chat_id": chat_id},
                    {"$set": {"chat_id": chat_id, "join_as": join_as,
                              "mute": bool(mute)}},
                    upsert=True,
                )
            elif action == "leave":
                await self.client.db["call_chats"].delete_one(
                    {"chat_id": chat_id}
                )

            dur = (datetime.datetime.now(datetime.UTC) - t0).total_seconds()
            uname = getattr(chat_obj, "username", None)
            gtitle = getattr(chat_obj, "title", None)
            label = gtitle or str(chat_id)
            if uname:
                label = f"{label} (@{uname})"
            await self._rich_final(
                event, text["head"], text["data"], dur,
                chat_label=label,
                chat_id=chat_id,
            )
