"""Temp mail (tempmail.plus) — bikin alamat, cek inbox, baca mail.

Tanpa API key. Endpoint publik ``tempmail.plus`` (mailto.plus / fexbox.org /
fexpost.com), masa hidup 48 jam. Alamat aktif disimpan di Mongo
(``tempmail`` koleksi, doc ``_id="active"``) biar bisa dipakai lintas command.
"""

import contextlib
import datetime
import html
import random
import re
import string

from pyrogram import filters
from pyrogram.errors import RPCError
from pyrogram.types import CallbackQuery, Message

from selfbot.listener import handler, reply
from selfbot.module import Module

API = "https://tempmail.plus/api"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
DOMAINS = ("mailto.plus", "fexbox.org", "fexpost.com")

CREATE_PATTERN = re.compile(r"^(?:tempmail|tmail|newmail)(?:\s+(\S+))?$", re.IGNORECASE)
INBOX_PATTERN = re.compile(r"^(?:inbox|mailbox|tmailbox)$", re.IGNORECASE)
READ_PATTERN = re.compile(r"^(?:read|tread)(?:\s+(\d+))?$", re.IGNORECASE)
DEL_PATTERN = re.compile(r"^(?:delmail|maildel)(?:\s+(\d+))$", re.IGNORECASE)
CB_PATTERN = re.compile(r"^tempmail/(box|new|inbox|read|del)(?:/(\d+))?$")


class TempMail(Module):
    name = "Temp Mail"
    cmds = "tempmail|tmail|newmail [name] · inbox · read {id} · delmail {id}"
    desc = {
        "tempmail": "Bikin / lihat alamat temp mail aktif (48 jam).",
        "inbox": "Daftar mail yang masuk.",
        "read": "Baca isi mail + lampiran.",
        "delmail": "Hapus satu mail.",
        "e.g.": "tempmail · tempmail zxlexa · inbox · read 2320586295",
    }

    # ── state ─────────────────────────────────────────────────────────
    async def _get_box(self) -> str | None:
        doc = await self.client.db.tempmail.find_one({"_id": "active"})
        if not doc:
            return None
        email = doc.get("email")
        created = doc.get("created") or 0
        # TTL tempmail.plus 48 jam — lewat itu anggap mati
        if not email or created + 47 * 3600 < datetime.datetime.now(datetime.UTC).timestamp():
            return None
        return email

    async def _save_box(self, email: str) -> None:
        await self.client.db.tempmail.update_one(
            {"_id": "active"},
            {"$set": {"email": email,
                      "created": datetime.datetime.now(datetime.UTC).timestamp()}},
            upsert=True,
        )

    # ── HTTP ──────────────────────────────────────────────────────────
    async def _get(self, path: str, params: dict) -> dict:
        r = await self.client.http.get(
            f"{API}/{path}", params=params,
            headers={"User-Agent": UA, "Accept": "application/json"}, timeout=20,
        )
        r.raise_for_status()
        return r.json() or {}

    async def _delete(self, path: str, params: dict) -> dict:
        r = await self.client.http.delete(
            f"{API}/{path}", params=params,
            headers={"User-Agent": UA, "Accept": "application/json"}, timeout=20,
        )
        r.raise_for_status()
        return r.json() or {}

    @staticmethod
    def _gen_name(n: int = 8) -> str:
        return "zx" + "".join(random.choices(string.ascii_lowercase + string.digits, k=n))

    async def _new_email(self, wanted: str | None) -> str:
        if wanted:
            if "@" in wanted:
                email = wanted.strip()
            else:
                email = f"{re.sub(r'[^a-z0-9._-]', '', wanted.lower())}@{DOMAINS[0]}"
        else:
            email = f"{self._gen_name()}@{DOMAINS[0]}"
        # sentuh box dulu biar alamat terdaftar resmi di server
        data = await self._get("box", {"email": email})
        if not data.get("result"):
            raise RuntimeError(f"alamat ditolak: {email}")
        await self._save_box(email)
        return email

    async def _list(self, email: str, limit: int = 10) -> dict:
        return await self._get("mails", {"email": email, "first_id": 0, "limit": limit})

    # ── kartu rich ────────────────────────────────────────────────────
    @staticmethod
    def _subj(m: dict) -> str:
        return str(m.get("subject") or "(tanpa subjek)").strip()

    async def _blocks_box(self, email: str) -> list:
        from selfbot import rp

        data = {}
        with contextlib.suppress(Exception):
            data = await self._get("box", {"email": email})
        ttl = data.get("ttl_minutes") or 2880
        left = await self._ttl_left(email, ttl)

        rows = [
            ["Alamat", email],
            ["Sisa", left],
            ["TTL", f"{ttl} menit (48 jam)"],
        ]
        trows = [[
            rp.table_cell([rp.bold("Detail")], is_header=True, align="left"),
            rp.table_cell([rp.bold("Nilai")], is_header=True, align="center"),
        ]]
        for k, v in rows:
            trows.append([
                rp.table_cell(k, align="left"),
                rp.table_cell(v, align="center"),
            ])
        return [
            rp.heading([rp.marked(rp.bold("Temp Mail"))], size=2),
            rp.para("Inbox publik 48 jam — jangan buat akun penting."),
            rp.table(trows, bordered=True, striped=True, compact=False),
            rp.buttons(
                rp.btn("Inbox", callback_data=b"tempmail/inbox", style=rp.Style.PRIMARY),
                rp.btn("Alamat Baru", callback_data=b"tempmail/new",
                       style=rp.Style.SUCCESS),
                rp.btn("Tutup", callback_data=b"0", style=rp.Style.DANGER),
                align="center",
            ),
        ]

    async def _ttl_left(self, email: str, ttl_minutes: int) -> str:
        doc = await self.client.db.tempmail.find_one({"_id": "active"})
        created = (doc or {}).get("created") or 0
        if created:
            end = created + ttl_minutes * 60
            left = max(0, int(end - datetime.datetime.now(datetime.UTC).timestamp()))
            h, m = divmod(left // 60, 60)
            return f"{h}j {m}m" if left else "kedaluwarsa"
        return f"{ttl_minutes // 60}j"

    async def _blocks_inbox(self, email: str) -> list:
        from selfbot import rp

        data = await self._list(email, 10)
        mails = data.get("mail_list") or []
        blocks = [
            rp.heading([rp.marked(rp.bold("Inbox"))], size=2),
            rp.para(rp.italic(email)),
        ]
        if not mails:
            blocks.append(rp.para("Belum ada mail masuk. Tunggu atau kirim tes ke alamat di atas."))
            blocks.append(rp.buttons(
                rp.btn("Refresh", callback_data=b"tempmail/inbox", style=rp.Style.PRIMARY),
                rp.btn("Alamat", callback_data=b"tempmail/box", style=rp.Style.DEFAULT),
                rp.btn("Tutup", callback_data=b"0", style=rp.Style.DANGER),
                align="center",
            ))
            return blocks

        for i, m in enumerate(mails, start=1):
            subj = self._subj(m)[:60]
            frm = str(m.get("from_mail") or m.get("from_name") or "?")[:40]
            tm = str(m.get("time") or "")
            att = int(m.get("attachment_count") or 0)
            tail = " · lampiran" if att else ""
            blocks.append(rp.para(
                rp.bold(f"{i}. {subj}"),
                f"\n   {frm}\n   {tm}{tail}  ·  id <code>{m.get('mail_id')}</code>",
            ))

        btns = []
        for m in mails[:5]:
            subj = self._subj(m)
            label = f"Baca: {subj[:22]}" + ("…" if len(subj) > 22 else "")
            btns.append(rp.btn(label, callback_data=f"tempmail/read/{m.get('mail_id')}".encode(),
                               style=rp.Style.DEFAULT))
        if btns:
            blocks.append(rp.buttons(*btns, align="stretch"))
        blocks.append(rp.buttons(
            rp.btn("Refresh", callback_data=b"tempmail/inbox", style=rp.Style.PRIMARY),
            rp.btn("Alamat", callback_data=b"tempmail/box", style=rp.Style.DEFAULT),
            rp.btn("Tutup", callback_data=b"0", style=rp.Style.DANGER),
            align="center",
        ))
        return blocks

    async def _blocks_read(self, email: str, mail_id: int) -> list:
        from selfbot import rp

        data = await self._get(f"mails/{mail_id}", {"email": email})
        if not data or data.get("result") in (False, "False", "false"):
            return [
                rp.heading([rp.marked(rp.bold("Mail tidak ditemukan"))], size=2),
                rp.para(rp.italic(f"{email} · id {mail_id}")),
                rp.buttons(
                    rp.btn("Inbox", callback_data=b"tempmail/inbox", style=rp.Style.PRIMARY),
                    rp.btn("Tutup", callback_data=b"0", style=rp.Style.DANGER),
                    align="center",
                ),
            ]

        subj = str(data.get("subject") or "(tanpa subjek)")
        frm = str(data.get("from_mail") or data.get("from") or "?")
        frm_name = str(data.get("from_name") or "").strip()
        date = str(data.get("date") or "")
        body = str(data.get("text") or "").strip()
        if not body:
            body = re.sub(r"<[^>]+>", " ", str(data.get("html") or ""))
            body = re.sub(r"\s+", " ", html.unescape(body)).strip()
        if not body:
            body = "(isi kosong)"
        body = body[:3500] + ("\n…(dipotong)" if len(body) > 3500 else "")

        blocks = [
            rp.heading([rp.marked(rp.bold(subj[:120]))], size=2),
            rp.para(rp.italic(f"Dari: {frm_name + ' <' + frm + '>' if frm_name else frm}")),
        ]
        if date:
            blocks.append(rp.para(rp.italic(f"Waktu: {date}")))
        blocks.append(rp.divider())
        blocks.append(rp.preformatted(body, language="text"))

        atts = data.get("attachments") or []
        if isinstance(atts, str):
            atts = []
        if atts:
            lines = "\n".join(
                f"- {a.get('name')} ({a.get('size')} B)" for a in atts[:10]
            )
            blocks.append(rp.para(rp.bold("Lampiran"), "\n", lines))

        blocks.append(rp.buttons(
            rp.btn("Inbox", callback_data=b"tempmail/inbox", style=rp.Style.PRIMARY),
            rp.btn("Hapus", callback_data=f"tempmail/del/{mail_id}".encode(),
                   style=rp.Style.DANGER),
            rp.btn("Tutup", callback_data=b"0", style=rp.Style.DANGER),
            align="center",
        ))
        return blocks

    # ── callback (edit kartu inline) ──────────────────────────────────
    async def _edit_inline(self, event: CallbackQuery, blocks: list) -> None:
        from pyrogram.raw import functions as rawfn
        from pyrogram.utils import unpack_inline_message_id

        from selfbot import rp

        bot = self.client.bot
        rich = rp.blocks_message(*blocks)
        raw = await rich.write(client=bot, chat_id=bot.me.id)
        await bot.invoke(rawfn.messages.EditInlineBotMessage(
            id=unpack_inline_message_id(event.inline_message_id),
            rich_message=raw,
        ))

    @handler(filters.regex(CB_PATTERN), 4)
    async def on_inline_callback(self, event: CallbackQuery) -> None:
        if not isinstance(event, CallbackQuery):
            return
        try:
            await event.answer("Loading...")
        except Exception:
            pass
        try:
            act, mid = CB_PATTERN.match(event.data).groups()
            email = await self._get_box()

            if act == "new":
                email = await self._new_email(None)
                await self._edit_inline(event, await self._blocks_box(email))
                return

            if not email:
                email = await self._new_email(None)

            if act == "box":
                await self._edit_inline(event, await self._blocks_box(email))
                return
            if act == "inbox":
                await self._edit_inline(event, await self._blocks_inbox(email))
                return
            if act == "read" and mid:
                await self._edit_inline(event, await self._blocks_read(email, int(mid)))
                return
            if act == "del" and mid:
                await self._delete(f"mails/{mid}", {"email": email})
                await self._edit_inline(event, await self._blocks_inbox(email))
                return
        except Exception as e:
            self.logger.warning(f"tempmail cb: {e!r}")
            with contextlib.suppress(Exception):
                await event.answer(f"Error: {e}"[:190], show_alert=True)

    # ── command masuk (pesan keluar akun utama) ───────────────────────
    @handler(filters.regex(CREATE_PATTERN), 1)
    async def on_message_out(self, event: Message) -> None:
        if not isinstance(event, Message):
            return
        try:
            wanted = (CREATE_PATTERN.match(str(event.content).strip()).group(1) or "").strip()
            if wanted.lower() == "new":
                wanted = ""
            email = await self._new_email(wanted or None)
        except Exception as e:
            await self.respond(event, f"<b>Temp mail gagal</b>\n<code>{html.escape(str(e)[:200])}</code>")
            return
        try:
            if not await self.rich_send(event, await self._blocks_box(email), prefix="tempmail"):
                raise RuntimeError("rich gagal")
        except Exception:
            await self.respond(
                event,
                self.fmtmsg("Temp Mail", {"Alamat": email, "TTL": "48 jam",
                                          "Lanjut": "ketik .inbox"}),
            )

    @handler(filters.regex(INBOX_PATTERN), 1)
    async def on_inbox(self, event: Message) -> None:
        if not isinstance(event, Message):
            return
        email = await self._get_box() or await self._new_email(None)
        try:
            await self.rich_send(event, await self._blocks_inbox(email), prefix="tempmail")
        except Exception as e:
            await self.respond(event, f"<b>Inbox gagal</b>\n<code>{html.escape(str(e)[:200])}</code>")

    @handler(filters.regex(READ_PATTERN), 1)
    async def on_read(self, event: Message) -> None:
        if not isinstance(event, Message):
            return
        mid = READ_PATTERN.match(str(event.content).strip()).group(1)
        if not mid:
            await self.respond(event, "<code>Pakai: read {mail_id} — lihat id di inbox.</code>")
            return
        email = await self._get_box() or await self._new_email(None)
        try:
            await self.rich_send(event, await self._blocks_read(email, int(mid)), prefix="tempmail")
        except Exception as e:
            await self.respond(event, f"<b>Read gagal</b>\n<code>{html.escape(str(e)[:200])}</code>")

    @handler(filters.regex(DEL_PATTERN), 1)
    async def on_del(self, event: Message) -> None:
        if not isinstance(event, Message):
            return
        mid = DEL_PATTERN.match(str(event.content).strip()).group(1)
        email = await self._get_box()
        if not email:
            await self.respond(event, "<code>Belum ada alamat. Ketik tempmail dulu.</code>")
            return
        try:
            await self._delete(f"mails/{mid}", {"email": email})
            await self.rich_send(event, await self._blocks_inbox(email), prefix="tempmail")
        except Exception as e:
            await self.respond(event, f"<b>Hapus gagal</b>\n<code>{html.escape(str(e)[:200])}</code>")
