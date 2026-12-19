import asyncio
import contextlib
import re

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler, reply
from selfbot.module import Module
from selfbot.tdlib import ensure_client, get_client

pattern_auth = re.compile(r"^td(auth)?(\s+(\S+))?$", re.IGNORECASE)
pattern_code = re.compile(r"^tdcode\s+(\S+)$", re.IGNORECASE)
pattern_pass = re.compile(r"^tdpass\s+(\S+)$", re.IGNORECASE)
pattern_state = re.compile(r"^tdstate$", re.IGNORECASE)
pattern_rich = re.compile(r"^tdrich\s+([\s\S]+)$", re.IGNORECASE)


class TDLib(Module):
    name = "TDLib Sidecar"
    cmds = ".tdauth [nomor]"
    desc = {
        "tdauth": "Login TDLib (sidecar rich native)",
        "tdcode": "Submit kode login TDLib",
        "tdpass": "Submit password 2FA TDLib",
        "tdstate": "Cek status TDLib",
        "tdrich": "Tes kirim kartu rich ke chat ini (HTML rich)",
    }

    async def on_starting(self) -> None:
        api_id = await self.getvar("TDLIB_API_ID")
        api_hash = await self.getvar("TDLIB_API_HASH")
        phone = await self.getvar("TDLIB_PHONE")
        if not api_id or not api_hash:
            self.logger.info("TDLIB_API_ID/TDLIB_API_HASH belum diisi — sidecar mati")
            return
        ensure_client(int(api_id), str(api_hash), str(phone or ""), self.client.loop)
        self.client.loop.create_task(self._pump_loop())

    async def _pump_loop(self) -> None:
        cli = get_client()
        while cli:
            await cli.pump()
            await asyncio.sleep(0.5)

    @handler(filters.regex(pattern_auth) & ~reply, 1)
    async def on_auth(self, event: Message) -> None:
        cli = get_client()
        if not cli:
            return await event.edit_text("<b>TDLIB_API_ID / TDLIB_API_HASH</b> belum diisi di .env")
        m = pattern_auth.match(self.message_text(event))
        phone = (m.group(3) or "").strip() if m else ""
        if phone and not cli.phone:
            cli.phone = phone
        await cli.pump()
        msg = await cli.login(cli.phone or None)
        if cli.ready.is_set():
            me = cli.me or {}
            return await event.edit_text(
                f"<b>TDLib udah login ✅</b>\n‣ Nama: <b>{me.get('first_name', '?')}</b>\n‣ ID: <code>{me.get('id', '?')}</code>"
            )
        await asyncio.sleep(2.0)
        await cli.pump()
        state = cli.auth_state.replace("authorizationState", "")
        if state == "WaitCode":
            msg = "Kode login dikirim ke Telegram lu — cek app, terus kirim <code>.tdcode &lt;kode&gt;</code>"
        elif state == "WaitPhoneNumber":
            msg = "Kirim <code>.tdauth 62xxx</code> (nomor akun selfbot)"
        await event.edit_text(f"<b>TDLib</b>\n‣ State: <b>{state}</b>\n‣ {msg}")

    @handler(filters.regex(pattern_code) & ~reply, 1)
    async def on_code(self, event: Message) -> None:
        cli = get_client()
        if not cli:
            return await event.edit_text("TDLib belum jalan — <code>.tdauth</code> dulu")
        code = pattern_code.match(self.message_text(event)).group(1)
        res = await cli.submit_code(code)
        await asyncio.sleep(2.0)
        await cli.pump()
        if cli.ready.is_set():
            me = cli.me or {}
            return await event.edit_text(
                f"<b>TDLib login sukses 🎉</b>\n‣ Nama: <b>{me.get('first_name', '?')}</b>\n‣ ID: <code>{me.get('id', '?')}</code>"
            )
        await event.edit_text(
            f"<b>TDLib</b>\n‣ {res}\n‣ State: <code>{cli.auth_state.replace('authorizationState', '')}</code>"
        )

    @handler(filters.regex(pattern_pass) & ~reply, 1)
    async def on_pass(self, event: Message) -> None:
        cli = get_client()
        if not cli:
            return await event.edit_text("TDLib belum jalan")
        pw = pattern_pass.match(self.message_text(event)).group(1)
        res = await cli.submit_password(pw)
        with contextlib.suppress(Exception):
            await event.delete()  # hapus pesan yang berisi password
        await asyncio.sleep(2.0)
        await cli.pump()
        if cli.ready.is_set():
            return await event.edit_text("<b>TDLib login sukses 🎉</b>")
        await self.client.app.send_message("me", f"<b>TDLib</b>\n‣ {res}")

    @handler(filters.regex(pattern_state) & ~reply, 1)
    async def on_state(self, event: Message) -> None:
        cli = get_client()
        if not cli:
            return await event.edit_text("TDLib belum jalan — <code>.tdauth</code> dulu")
        await cli.pump()
        state = cli.auth_state.replace("authorizationState", "")
        status = "login ✅" if cli.ready.is_set() else state
        me = cli.me or {}
        await event.edit_text(
            f"<b>TDLib</b>\n‣ Status: <b>{status}</b>\n‣ ID: <code>{me.get('id', '-')}</code>\n‣ DB: <code>tdlib_db/</code>"
        )

    @handler(filters.regex(pattern_rich) & ~reply, 1)
    async def on_rich(self, event: Message) -> None:
        cli = get_client()
        if not cli or not cli.ready.is_set():
            return await event.edit_text("TDLib belum login — <code>.tdauth</code> dulu")
        html = pattern_rich.match(self.message_text(event)).group(1)
        res = await cli.send_rich(event.chat.id, html)
        if res.get("@type") == "error":
            return await event.edit_text(f"<b>Gagal:</b> <code>{res.get('message')}</code>")
        with contextlib.suppress(Exception):
            await event.delete()
