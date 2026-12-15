"""Anti-Delete — PM yang dihapus dilaporin ke grup log.

Cache semua pesan PM (masuk & keluar, teks + media) ke disk.
Pas ada yang delete → kirim salinan + info ke grup log.
Command: .antidel (on|off|clear) — default ON.
"""
import asyncio
import contextlib
import json
import os
import re
import time

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler
from selfbot.module import Module

LOG_CHAT = -1004455876342
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "antidel_cache")
CACHE_DB = os.path.join(CACHE_DIR, "cache.json")
PATTERN = re.compile(r"^\.?antidel(?:\s+(on|off|clear))?\s*$", re.IGNORECASE)

# Media yang di-cache (max 50MB biar gak boncos disk)
MEDIA_LIMIT = 50 * 1024 * 1024


def _load():
    try:
        with open(CACHE_DB) as f:
            return json.load(f)
    except Exception:
        return {}


def _save(db):
    with contextlib.suppress(Exception):
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = CACHE_DB + ".tmp"
        with open(tmp, "w") as f:
            json.dump(db, f)
        os.replace(tmp, CACHE_DB)


def _key(msg: Message):
    return f"{msg.chat.id}:{msg.id}"


def _enabled():
    st = _load().get("_state", "on")
    return st != "off"


class AntiDelete(Module):
    name = "Anti Delete"
    cmds = ".antidel (on|off|clear)"
    desc = {
        "antidel": "Status & info (default ON)",
        "antidel on/off": "Nyalakan / matikan",
        "antidel clear": "Bersihkan cache",
        "e.g.": ".antidel off",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        os.makedirs(CACHE_DIR, exist_ok=True)
        self.db = _load()

    # ── cache: semua pesan PM (masuk & keluar) ─────────────────

    async def _cache(self, event: Message):
        if not event.chat or event.chat.type.name != "PRIVATE":
            return
        if event.service or not _enabled():
            return
        entry = {
            "chat_id": event.chat.id,
            "msg_id": event.id,
            "from": getattr(getattr(event, "from_user", None), "first_name", "?"),
            "user_id": getattr(getattr(event, "from_user", None), "id", 0),
            "date": int(event.date.timestamp()) if event.date else int(time.time()),
            "direction": "out" if event.outgoing else "in",
            "text": event.text or event.caption or "",
            "file": None,
        }
        media = (event.photo or event.video or event.audio or event.voice
                 or event.video_note or event.sticker or event.animation or event.document)
        if media:
            if (getattr(media, "file_size", 0) or 0) <= MEDIA_LIMIT:
                fname = f"{event.chat.id}_{event.id}"
                with contextlib.suppress(Exception):
                    path = await self.client.app.download_media(event, file_name=os.path.join(CACHE_DIR, fname))
                    if path and os.path.exists(path):
                        entry["file"] = path
        self.db[_key(event)] = entry
        # simpan id biar hemat, buang cache > 500 entri
        if len([k for k in self.db if k != "_state"]) > 500:
            oldest = sorted(
                (k for k in self.db if k != "_state"),
                key=lambda k: self.db[k].get("date", 0),
            )[:100]
            for k in oldest:
                e = self.db.pop(k, None)
                if e and e.get("file"):
                    with contextlib.suppress(Exception):
                        os.remove(e["file"])
        _save(self.db)

    @handler(filters.private & (filters.text | filters.media), 99)
    async def on_message_in(self, event: Message) -> None:
        await self._cache(event)

    # pesan keluar (PM lu sendiri) juga ke-cache via event message_out
    @handler(filters.private & (filters.text | filters.media), 99)
    async def on_message_out(self, event: Message) -> None:
        await self._cache(event)

    # ── delete → lapor ke grup log ─────────────────────────────

    async def on_deleted(self, client, messages: list) -> None:
        if not _enabled():
            return
        for m in messages or []:
            mid = getattr(m, "id", None)
            if mid is None:
                continue
            chat_id = getattr(m, "chat_id", None)
            keys = []
            if chat_id:
                keys.append(f"{chat_id}:{mid}")
            keys += [k for k in self.db if k.endswith(f":{mid}")]
            for k in keys:
                entry = self.db.pop(k, None)
                if not entry:
                    continue
                await self._report(entry)
                break
        _save(self.db)

    async def _report(self, entry):
        when = time.strftime("%H:%M %d/%m", time.localtime(entry.get("date", 0)))
        who = entry.get("from") or str(entry.get("user_id", "?"))
        arah = "→ lu" if entry.get("direction") == "out" else "→ lu (diterima)"
        cap = (f"<b>🗑 Anti-Delete</b>\n"
               f"‣ <b>Dari:</b> {who} (<code>{entry.get('user_id', '?')}</code>) {arah}\n"
               f"‣ <b>Kirim:</b> {when}  •  <b>Delete:</b> baru aja")
        if entry.get("text"):
            cap += f"\n\n<blockquote>{entry['text'][:1000]}</blockquote>"
        try:
            if entry.get("file") and os.path.exists(entry["file"]):
                sent = await self.client.app.send_document(LOG_CHAT, entry["file"], caption=cap)
            else:
                sent = await self.client.app.send_message(LOG_CHAT, cap)
            # hapus file biar gak numpuk (udah terkirim)
            if entry.get("file"):
                with contextlib.suppress(Exception):
                    os.remove(entry["file"])
        except Exception as e:
            self.logger.warning(f"antidel report gagal: {e!r}")

    # ── command ────────────────────────────────────────────────

    @handler(PATTERN, 1)
    async def on_command(self, event: Message) -> None:
        arg = (PATTERN.match(self.message_text(event).strip()).group(1) or "").lower()
        db = _load()
        if arg == "on":
            db["_state"] = "on"
            _save(db)
            await event.edit_text("<b>Anti-Delete: ✅ ON</b>\nPM yang dihapus → lapor ke grup log.")
        elif arg == "off":
            db["_state"] = "off"
            _save(db)
            await event.edit_text("<b>Anti-Delete: 🚫 OFF</b>")
        elif arg == "clear":
            self.db = {}
            _save(self.db)
            with contextlib.suppress(Exception):
                for f in os.listdir(CACHE_DIR):
                    if f != "cache.json":
                        with contextlib.suppress(Exception):
                            os.remove(os.path.join(CACHE_DIR, f))
            await event.edit_text("<b>Cache Anti-Delete bersih 🧹</b>")
        else:
            state = "✅ ON" if db.get("_state", "on") != "off" else "🚫 OFF"
            n = len([k for k in db if k != "_state"])
            await event.edit_text(
                f"<b>🗑 Anti-Delete: {state}</b>\n"
                f"‣ Cache: <code>{n}</code> pesan PM\n"
                f"‣ Log → grup <code>{LOG_CHAT}</code>\n"
                f"‣ <code>.antidel on|off|clear</code>")
