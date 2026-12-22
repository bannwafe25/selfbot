"""TTL Guard — simpan permanen media view-once / self-destruct ke grup log.

Raw handler (MTProto layer): media dgn ttl_seconds di raw update di-download
segera saat datang (sebelum dibuka di device lain → timer jalan), lalu
re-upload ke grup log. Photo/video/vnote/voice/animation/audio/document.
Command: .ttl (status).
"""
import asyncio
import html
import io
import re
import time
from collections import deque
from typing import NamedTuple

from pyrogram import filters, raw
from pyrogram.errors import FloodWait
from pyrogram.file_id import FileId, FileType, ThumbnailSource
from pyrogram.handlers import CallbackQueryHandler, RawUpdateHandler

from selfbot.listener import handler
from selfbot.module import Module

LOG_CHAT = -1004455876342
VIEW_ONCE = 0x7FFFFFFF
PROCESSED_TTL = 600
FLOOD_WAIT_LIMIT = 60
CHUNK_SIZE = 512 * 1024
MAX_FAST_BYTES = 20 * 1024 * 1024
DEFAULT_NOTE_LENGTH = 384

_PROCESSED = {}
_STATS = {"saved": 0, "failed": 0, "lost": 0}
_LAST = deque(maxlen=8)
_KINDS = {"photo": "Foto", "video": "Video", "video_note": "Video Note",
          "animation": "GIF", "voice": "Voice", "audio": "Audio",
          "document": "File", "?": "?"}
_EXT = {"photo": ".jpg", "video": ".mp4", "video_note": ".mp4",
        "animation": ".mp4", "voice": ".ogg", "audio": ".mp3", "document": ".bin"}


class _Media(NamedTuple):
    kind: str
    file_id: str
    location: object
    dc_id: int
    file_name: str
    file_size: int
    duration: int = 0
    width: int = 0
    height: int = 0
    performer: str = ""
    title: str = ""
    supports_streaming: bool = False


class _NeedsSlowPath(Exception):
    pass


def _seen(key) -> bool:
    now = time.monotonic()
    for k, ts in list(_PROCESSED.items()):
        if now - ts > PROCESSED_TTL:
            _PROCESSED.pop(k, None)
    if key in _PROCESSED:
        return True
    _PROCESSED[key] = now
    return False


def _event(kind, outcome, detail=""):
    _LAST.appendleft((time.strftime("%H:%M:%S"), _KINDS.get(kind, kind or "?"), outcome, detail[:160]))


def _safe_name(name):
    name = (name or "").replace("\\", "/").split("/")[-1].strip()
    return re.sub(r"[^\w.\-() ]+", "_", name).lstrip(".")[:80]


def _upload_name(client, kind, given, mime):
    safe = _safe_name(given)
    if safe and mime and client.guess_mime_type(safe) == mime:
        return safe
    ext = (client.guess_extension(mime) if mime else None) or _EXT[kind]
    return f"{kind}_{time.strftime('%Y%m%d-%H%M%S')}{ext}"


def _largest_photo_size(photo):
    best = None
    for size in getattr(photo, "sizes", None) or []:
        if isinstance(size, raw.types.PhotoSize):
            cand = (size.type, size.size)
        elif isinstance(size, raw.types.PhotoSizeProgressive):
            cand = (size.type, max(size.sizes or [0]))
        else:
            continue
        if best is None or cand[1] > best[1]:
            best = cand
    return best


def _photo_media(client, photo):
    if not isinstance(photo, raw.types.Photo):
        return None
    best = _largest_photo_size(photo)
    if best is None:
        return None
    file_id = FileId(
        file_type=FileType.PHOTO, dc_id=photo.dc_id, media_id=photo.id,
        access_hash=photo.access_hash, file_reference=photo.file_reference,
        thumbnail_source=ThumbnailSource.THUMBNAIL, thumbnail_file_type=FileType.PHOTO,
        thumbnail_size=best[0], volume_id=0, local_id=0,
    ).encode()
    return _Media(
        kind="photo", file_id=file_id,
        location=raw.types.InputPhotoFileLocation(
            id=photo.id, access_hash=photo.access_hash,
            file_reference=photo.file_reference, thumb_size=best[0]),
        dc_id=photo.dc_id, file_name=_upload_name(client, "photo", "", "image/jpeg"),
        file_size=best[1])


def _document_media(client, doc):
    if not isinstance(doc, raw.types.Document):
        return None
    attributes = {type(a): a for a in doc.attributes or []}
    video = attributes.get(raw.types.DocumentAttributeVideo)
    audio = attributes.get(raw.types.DocumentAttributeAudio)
    if raw.types.DocumentAttributeAnimated in attributes:
        kind, file_type = "animation", FileType.ANIMATION
    elif video is not None and video.round_message:
        kind, file_type = "video_note", FileType.VIDEO_NOTE
    elif video is not None:
        kind, file_type = "video", FileType.VIDEO
    elif audio is not None and audio.voice:
        kind, file_type = "voice", FileType.VOICE
    elif audio is not None:
        kind, file_type = "audio", FileType.AUDIO
    else:
        kind, file_type = "document", FileType.DOCUMENT
    given = getattr(attributes.get(raw.types.DocumentAttributeFilename), "file_name", "") or ""
    file_id = FileId(
        file_type=file_type, dc_id=doc.dc_id, media_id=doc.id,
        access_hash=doc.access_hash, file_reference=doc.file_reference,
    ).encode()
    return _Media(
        kind=kind, file_id=file_id,
        location=raw.types.InputDocumentFileLocation(
            id=doc.id, access_hash=doc.access_hash,
            file_reference=doc.file_reference, thumb_size=""),
        dc_id=doc.dc_id, file_name=_upload_name(client, kind, given, doc.mime_type or ""),
        file_size=doc.size or 0,
        duration=getattr(video or audio, "duration", 0) or 0,
        width=getattr(video, "w", 0) or 0, height=getattr(video, "h", 0) or 0,
        performer=getattr(audio, "performer", "") or "",
        title=getattr(audio, "title", "") or "",
        supports_streaming=bool(getattr(video, "supports_streaming", False)))


def inspect_media(client, media):
    if isinstance(media, raw.types.MessageMediaPhoto):
        return _photo_media(client, media.photo)
    if isinstance(media, raw.types.MessageMediaDocument):
        return _document_media(client, media.document)
    return None


async def _fast_download(client, spec):
    if spec.location is None:
        raise _NeedsSlowPath("no file location")
    if spec.file_size and spec.file_size > MAX_FAST_BYTES:
        raise _NeedsSlowPath(f"{spec.file_size} bytes over fast-path limit")
    if spec.dc_id != await client.storage.dc_id():
        raise _NeedsSlowPath(f"file di DC {spec.dc_id}")
    data = bytearray()
    offset = 0
    while True:
        result = await client.invoke(raw.functions.upload.GetFile(
            location=spec.location, offset=offset, limit=CHUNK_SIZE))
        if not isinstance(result, raw.types.upload.File):
            raise _NeedsSlowPath(type(result).__name__)
        chunk = result.bytes
        data += chunk
        offset += len(chunk)
        if len(chunk) < CHUNK_SIZE or (spec.file_size and offset >= spec.file_size):
            break
        if offset > MAX_FAST_BYTES:
            raise _NeedsSlowPath("file kept growing")
    return bytes(data)


async def _fetch(client, spec, tried):
    try:
        data = await _fast_download(client, spec)
        if data and (not spec.file_size or len(data) >= spec.file_size):
            buf = io.BytesIO(data)
            buf.name = spec.file_name
            return buf
        tried.append(f"fast ({len(data)}/{spec.file_size})")
    except FloodWait:
        raise
    except _NeedsSlowPath as e:
        tried.append(f"fast declined ({e})")
    except Exception as e:
        tried.append(f"fast ({type(e).__name__}: {e})")
    buf = await client.download_media(spec.file_id, in_memory=True)
    if buf is None:
        tried.append("library: kosong")
        return None
    buf.seek(0, io.SEEK_END)
    size = buf.tell()
    buf.seek(0)
    if size == 0:
        buf.close()
        tried.append("library: 0 bytes")
        return None
    buf.name = spec.file_name
    return buf


def _sender(users, user_id):
    u = users.get(user_id) if isinstance(users, dict) else None
    if u:
        parts = [x for x in (u.first_name, u.last_name) if x]
        return " ".join(parts) or str(user_id), (u.username or "")
    return str(user_id), ""


def _ttl_label(ttl):
    return "view once 👁" if ttl == VIEW_ONCE else f"self-destruct ⏳ {ttl}s"


async def _resend(client, spec, buf, caption):
    buf.seek(0)
    kind = spec.kind
    if kind == "photo":
        await client.send_photo(LOG_CHAT, buf, caption=caption)
    elif kind == "voice":
        await client.send_voice(LOG_CHAT, buf, caption=caption, duration=spec.duration)
    elif kind == "video":
        await client.send_video(LOG_CHAT, buf, caption=caption, duration=spec.duration,
                                width=spec.width, height=spec.height,
                                supports_streaming=spec.supports_streaming)
    elif kind == "animation":
        await client.send_animation(LOG_CHAT, buf, caption=caption, duration=spec.duration,
                                    width=spec.width, height=spec.height)
    elif kind == "audio":
        await client.send_audio(LOG_CHAT, buf, caption=caption, duration=spec.duration,
                                performer=spec.performer or None, title=spec.title or None)
    elif kind == "video_note":
        try:
            await client.send_video_note(LOG_CHAT, buf, duration=spec.duration,
                                         length=spec.width or DEFAULT_NOTE_LENGTH)
            await client.send_message(LOG_CHAT, caption)
            return
        except Exception:
            buf.seek(0)
            await client.send_video(LOG_CHAT, buf,
                                    caption=f"{caption}\n⚠️ disimpan sbg video biasa",
                                    duration=spec.duration,
                                    width=spec.width or DEFAULT_NOTE_LENGTH,
                                    height=spec.height or DEFAULT_NOTE_LENGTH)
            return
    else:
        await client.send_document(LOG_CHAT, buf, caption=caption, force_document=True)


class TTLGuard(Module):
    name = "TTL Guard"
    cmds = ".ttl"
    desc = {"ttl": "Status simpanan media view-once/self-destruct",
            "e.g.": ".ttl"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.client.app.add_handler(
            RawUpdateHandler(self._raw_update), -2)
        self.client.bot.add_handler(
            CallbackQueryHandler(self._ttl_cb, filters=filters.regex(r"^ttl:close$")))

    async def _ttl_cb(self, client, cq):
        import contextlib
        from pyrogram.types import CallbackQuery
        if not isinstance(cq, CallbackQuery):
            return
        await cq.answer("🗑 Ditutup")
        if cq.message:
            with contextlib.suppress(Exception):
                await cq.message.delete()

    async def _raw_update(self, client, update, users, chats):
        if not isinstance(update, raw.types.UpdateNewMessage):
            return
        message = update.message
        if not isinstance(message, raw.types.Message):
            return
        ttl = getattr(message.media, "ttl_seconds", None)
        if not ttl or message.out:
            return
        if not isinstance(message.peer_id, raw.types.PeerUser):
            return
        chat_id = message.peer_id.user_id
        me = getattr(client, "me", None)
        if me and chat_id == me.id:
            return
        if _seen((chat_id, message.id)):
            return
        kind = "?"
        sender, username = _sender(users, chat_id)
        try:
            spec = inspect_media(client, message.media)
            if spec:
                kind = spec.kind
                tried = []
                buf = await _fetch(client, spec, tried)
            else:
                buf, tried = None, ["update tanpa payload"]
        except FloodWait as e:
            if e.value <= FLOOD_WAIT_LIMIT:
                await asyncio.sleep(e.value)
            _PROCESSED.pop((chat_id, message.id), None)
            _event(kind, "FloodWait", f"{e.value}s")
            return
        except Exception as e:
            _STATS["failed"] += 1
            _event(kind, "Gagal", f"{type(e).__name__}: {e}")
            return
        if buf is None:
            _STATS["lost"] += 1
            _event(kind, "Hilang", " | ".join(tried))
            with_now = f"<code>{html.escape(sender)}</code> (@{username})" if username else html.escape(sender)
            await self._warn(f"⚠️ Media {_KINDS.get(kind, kind)} dari {with_now} "
                             f"gak bisa diselamatkan:\n<code>{html.escape(' | '.join(tried))}</code>")
            return
        cap = (f"<b>👁 View-Once Ditangkap</b>\n"
               f"‣ <b>Dari:</b> {html.escape(sender)}{f' (@{username})' if username else ''} "
               f"<code>{chat_id}</code>\n"
               f"‣ <b>Jenis:</b> {_KINDS.get(kind, kind)}  •  {_ttl_label(ttl)}\n"
               f"‣ <b>Jam:</b> {time.strftime('%H:%M %d/%m')}")
        if message.message:
            cap += f"\n\n<blockquote>{html.escape(message.message[:1000])}</blockquote>"
        try:
            ok = await self._rich_save(spec, buf, sender, username, chat_id, ttl, message.message)
            if not ok:
                await _resend(client, spec, buf, cap)
            _STATS["saved"] += 1
            _event(kind, "Tersimpan")
        except FloodWait as e:
            if e.value <= FLOOD_WAIT_LIMIT:
                await asyncio.sleep(e.value)
                try:
                    await _resend(client, spec, buf, cap)
                    _STATS["saved"] += 1
                    _event(kind, "Tersimpan")
                    return
                except Exception as e2:
                    _STATS["failed"] += 1
                    _event(kind, "Gagal kirim", f"{type(e2).__name__}: {e2}")
                    return
            _STATS["failed"] += 1
            _event(kind, "Gagal kirim", f"FloodWait {e.value}s")
        except Exception as e:
            _STATS["failed"] += 1
            _event(kind, "Gagal kirim", f"{type(e).__name__}: {e}")
            await self._warn(f"⚠️ Kirim ulang gagal: <code>{html.escape(f'{type(e).__name__}: {e}')}</code> "
                             f"(media masih di buffer memori — hilang setelah ini)")

    async def _rich_save(self, spec, buf, sender, username, chat_id, ttl, text):
        """Kartu rich: media view-once di dalam kartu + tabel info.

        Kirim langsung via rp.send (bot) — bukan inline, jadi bebas
        FloodWait SendInlineBotResult. Return False kalau kind tidak
        didukung block (video_note) atau rich gagal → fallback HTML.
        """
        try:
            from selfbot import rp
            from pyrogram.enums import ButtonStyle as BS
            from selfbot.methods.format import ce

            buf.seek(0)
            k = spec.kind
            if k == "photo":
                media = rp.photo_block(rp.photo_media(buf))
            elif k == "video":
                media = rp.video_block(rp.video_media(
                    buf, duration=spec.duration, width=spec.width,
                    height=spec.height, supports_streaming=spec.supports_streaming))
            elif k == "animation":
                media = rp.animation_block(rp.animation_media(
                    buf, duration=spec.duration, width=spec.width, height=spec.height))
            elif k == "voice":
                media = rp.voice_block(rp.voice_media(buf, duration=spec.duration))
            elif k == "audio":
                media = rp.audio_block(rp.audio_media(
                    buf, duration=spec.duration,
                    performer=spec.performer or "", title=spec.title or ""))
            elif k == "document":
                media = rp.document_block(rp.document_media(buf))
            else:  # video_note & lain-lain → tanpa block
                return False

            who = f"{html.escape(sender)}{f' (@{username})' if username else ''}"
            blocks = [
                rp.heading([ce("emo_warn", "👁"), " ", rp.marked(rp.bold("View-Once Ditangkap"))], size=2),
                media,
                rp.table([
                    [rp.table_cell([ce("emo_profil", "🥸"), rp.bold(" Info")], is_header=True, align="left"),
                     rp.table_cell([ce("emo_speed", "📊"), rp.bold("Detail")], is_header=True, align="center")],
                    [rp.table_cell([ce("emo_profil", "🥸"), " Dari"], align="left"),
                     rp.table_cell(who, align="center")],
                    [rp.table_cell([ce("emo_mode", "⚙️"), " Jenis"], align="left"),
                     rp.table_cell(f"{_KINDS.get(k, k)}  •  {_ttl_label(ttl)}", align="center")],
                    [rp.table_cell([ce("emo_uptime", "⏱"), " Jam"], align="left"),
                     rp.table_cell(time.strftime("%H:%M %d/%m"), align="center")],
                ], bordered=True, striped=True, compact=False),
                rp.buttons(rp.btn([ce("emo_tutup", "❌")], callback_data=b"ttl:close", style=BS.DANGER)),
            ]
            if text:
                blocks.append(rp.expandable_quote(html.escape(text[:1000])))
            cap = (f"<b>👁 View-Once Ditangkap</b>\n‣ <b>Dari:</b> {who} <code>{chat_id}</code>\n"
                   f"‣ <b>Jenis:</b> {_KINDS.get(k, k)}  •  {_ttl_label(ttl)}")
            await rp.send(self.client.bot, LOG_CHAT, rp.blocks_message(*blocks), fallback_text=cap)
            return True
        except Exception:
            return False

    async def _warn(self, text):
        try:
            await self.client.app.send_message(LOG_CHAT, text)
        except Exception:
            pass

    @handler(filters.regex(r"^\.?ttl\s*$"), 1)
    async def on_message_out(self, event):
        s = _STATS
        n = len(_LAST)
        rows = "\n".join(f"‣ <code>{t}</code> {k}: <b>{o}</b> {d}" for t, k, o, d in _LAST) or "‣ (kosong)"
        await event.edit_text(
            f"<b>👁 TTL Guard</b>\n"
            f"‣ Tersimpan: <b>{s['saved']}</b>  •  Gagal: <b>{s['failed']}</b>  •  Hilang: <b>{s['lost']}</b>\n"
            f"‣ Log → grup <code>{LOG_CHAT}</code>\n\n"
            f"<b>Aktivitas terakhir ({n}):</b>\n{rows}")
