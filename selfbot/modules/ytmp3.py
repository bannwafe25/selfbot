import asyncio
import contextlib
import html
import os
import re
import tempfile

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler
from selfbot.module import Module

pattern = re.compile(r"^song(?:\s+([\s\S]+))?$", re.IGNORECASE)


def _yt_id_from_link(text: str) -> str | None:
    """Ambil video ID dari link YouTube (watch/shorts/youtu.be) atau return None."""
    m = re.search(
        r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([\w-]{11})",
        text,
    )
    return m.group(1) if m else None


def _yt_search(query: str) -> tuple[str, str, str] | None:
    """Cari video di YouTube via yt-dlp (ytsearch)."""
    import json
    import subprocess

    cmd = [
        "yt-dlp", "--no-warnings", "--flat-playlist", "--dump-json",
        f"ytsearch1:{query}",
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        vid = d.get("id")
        if vid:
            title = d.get("title") or ""
            author = d.get("channel") or d.get("uploader") or ""
            return vid, title, author
    return None


def _ytdlp_download(video_id: str, dest: str, video: bool = False):
    """Download audio via yt-dlp (sinkron — panggil dari executor)."""
    import subprocess

    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    cookies = os.path.normpath(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "cookies.txt"))
    cmd = [
        "yt-dlp", "--no-warnings", "--quiet", "--geo-bypass",
        "--no-part", "--concurrent-fragments", "6",
        "--socket-timeout", "10", "--throttled-rate", "100K",
        "--retry-sleep", "1",
        "--no-write-thumbnail", "--no-write-info-json",
        "--no-embed-metadata", "--no-embed-chapters", "--no-embed-subs",
        "--extractor-args", "youtube:player_js_version=actual",
        "--js-runtimes", "node",
        "-o", dest,
        "-f", "bestaudio[acodec=opus]/bestaudio[ext=m4a]/bestaudio",
    ]
    if os.path.isfile(cookies):
        cmd += ["--cookies", cookies]
    cmd += ["--no-playlist", "--force-ipv4",
            f"https://www.youtube.com/watch?v={video_id}",
            "--print", "after_move:filepath"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(f"ytdlp fail: {(r.stderr or 'no file')[-200:]}")
    printed = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
    if printed:
        dest = printed[-1]
    if not os.path.exists(dest) or os.path.getsize(dest) < 10000:
        raise RuntimeError("file kecil/kosong")
    return dest


async def _download_audio_async(video_id: str, dest: str) -> None:
    """Download audio via yt-dlp (jalankan di executor biar gak blokir event loop)."""
    import asyncio

    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _ytdlp_download, video_id, dest, False)


class YtMp3(Module):
    name = "YT MP3"
    cmds = "song {link|judul}"
    desc = {
        "{link|judul}": "Link YouTube atau judul lagu — kirim audio ke chat.",
        "e.g.": "ytmp3 melukis senja",
    }

    @handler(filters.regex(pattern), 1)
    async def on_message_out(self, event: Message) -> None:
        query = (pattern.match(str(event.content).strip()).group(1) or "").strip()

        # Reply ke pesan berisi link?
        if not query and event.reply_to_message:
            query = (event.reply_to_message.text or event.reply_to_message.caption or "").strip()

        if not query:
            await self.respond(event, "<code>Usage: ytmp3 {link|judul}</code>")
            return

        status = await self.respond(event, "<code>Mencari...</code>")

        vid = _yt_id_from_link(query)
        if vid:
            title = query[:100]
            author = ""
        else:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, _yt_search, query)
            if not result:
                await self._edit(status, "<code>Lagu gak ketemu.</code>")
                return
            vid, title, author = result

        with contextlib.suppress(Exception):
            await status.edit(f"<code>Downloading: {html.escape(title or vid)}</code>")

        tmp_dir = tempfile.mkdtemp(prefix="ytmp3_")
        dest = os.path.join(tmp_dir, f"{vid}.m4a")
        try:
            await _download_audio_async(vid, dest)
        except Exception as e:
            with contextlib.suppress(Exception):
                await status.edit(f"<code>Download gagal: {e}</code>")
            with contextlib.suppress(Exception):
                import shutil
                shutil.rmtree(tmp_dir, True)
            return

        dur_s = 0
        try:
            proc = await asyncio.create_subprocess_exec(
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "csv=p=0", dest,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await proc.communicate()
            dur_s = int(float(out.decode().strip() or 0))
        except Exception:
            pass

        t = html.escape((title or vid)[:200])
        cap = f"<b>{t}</b>"
        if author:
            cap += f"\n{html.escape(author[:100])}"
        if dur_s:
            cap += f"\n{dur_s // 60}:{dur_s % 60:02d}"

        with contextlib.suppress(Exception):
            await status.delete()
        try:
            await self.client.app.send_audio(
                event.chat.id, dest, caption=cap,
                duration=dur_s or 0, performer=author or None,
                title=(title or vid)[:64],
            )
        except Exception as e:
            with contextlib.suppress(Exception):
                await self.respond(event, f"<code>Kirim gagal: {e}</code>")
        finally:
            with contextlib.suppress(Exception):
                import shutil
                shutil.rmtree(tmp_dir, True)
            with contextlib.suppress(Exception):
                await event.delete()

    async def _edit(self, msg, text: str) -> None:
        with contextlib.suppress(Exception):
            await msg.edit(text)
