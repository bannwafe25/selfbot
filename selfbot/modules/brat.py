import asyncio
import html
import io
import os
import re
import tempfile
import uuid

from PIL import Image
from pyrogram import filters
from pyrogram.types import Message, ReplyParameters

from selfbot.listener import handler
from selfbot.module import Module
from selfbot.apis import FERDEV_APIKEY, FERDEV_BRAT, FERDEV_BRATVID, FERDEV_BRATV2

pattern = re.compile(r"^brat(?:\s+([\s\S]+))?$", re.IGNORECASE)


class Brat(Module):
    name = "Brat"
    cmds = "brat (-v|-c)? {text}"
    desc = {
        "text": "Text to render as brat image/video.",
        "-v": "Send as animated sticker.",
        "-c": "Pink/cewek style.",
        "e.g.": "brat -c hello world",
    }

    @handler(filters.regex(pattern), 1)
    async def on_message_out(self, event: Message) -> None:
        await self.respond(event, "<code>Generating...</code>")

        raw = (pattern.match(str(event.content).strip()).group(1) or "").strip()
        text, mode = self._parse_args(raw)

        if not text and event.reply_to_message:
            text = self.message_text(event.reply_to_message).strip()

        if not text:
            await self.respond(
                event,
                "<code>Usage: brat (-v|-c) {text} or reply to a message.</code>",
            )
            return

        sticker_path = None
        try:
            if mode == "video":
                url = FERDEV_BRATVID
            elif mode == "cewek":
                url = FERDEV_BRATV2
            else:
                url = FERDEV_BRAT

            resp = await self.client.http.get(
                url,
                params={"text": text, "apikey": FERDEV_APIKEY},
                timeout=90,
            )
            if resp.status_code != 200:
                raise RuntimeError(f"API error: HTTP {resp.status_code}")

            sticker_path = await _to_sticker(resp.content, mode == "video")

            reply_id = event.reply_to_message_id or event.id
            await self.client.app.send_sticker(
                chat_id=event.chat.id,
                sticker=sticker_path,
                reply_parameters=ReplyParameters(message_id=reply_id),
            )
            await event.delete()
        except Exception as e:
            await self.respond(
                event,
                f"<b>Brat failed</b>\n\n<code>{html.escape(str(e)[:300])}</code>",
            )
        finally:
            if sticker_path and os.path.exists(sticker_path):
                try:
                    os.remove(sticker_path)
                except OSError:
                    pass

    @staticmethod
    def _parse_args(raw: str) -> tuple[str, str]:
        mode = "image"
        words = []
        for token in raw.split():
            low = token.lower()
            if low in ("-v", "--video"):
                mode = "video"
            elif low in ("-c", "--cewek"):
                mode = "cewek"
            else:
                words.append(token)
        return " ".join(words).strip(), mode


async def _to_sticker(raw: bytes, animated: bool) -> str:
    """Normalisasi hasil API brat jadi berkas stiker yang diterima Telegram.

    Telegram hanya menerima stiker 512x512 WebP (statis) atau WebM VP9
    (animasi), sedangkan API memberi PNG/GIF 700x700. Konversi wajib,
    kalau tidak send_sticker ditolak server.
    """
    base = os.path.join(tempfile.gettempdir(), f"brat_{uuid.uuid4().hex}")

    if not animated:
        out = base + ".webp"

        def _sync() -> None:
            im = Image.open(io.BytesIO(raw)).convert("RGBA")
            im.resize((512, 512), Image.LANCZOS).save(out, "WEBP", quality=92)

        await asyncio.to_thread(_sync)
        return out

    in_path = base + ".src"
    out = base + ".webm"
    with open(in_path, "wb") as f:
        f.write(raw)

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-loglevel", "error", "-i", in_path,
        "-c:v", "libvpx-vp9", "-b:v", "256k", "-an",
        "-vf", "scale=512:512:force_original_aspect_ratio=decrease,"
               "pad=512:512:(ow-iw)/2:(oh-ih)/2:color=black,fps=30",
        out,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.wait()

    try:
        os.remove(in_path)
    except OSError:
        pass

    if proc.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("Failed to convert video to WebM sticker")
    return out
