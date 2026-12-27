import asyncio
import contextlib
import html
import json
import os
import re
import tempfile
import time
import urllib.parse
import urllib.request

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler
from selfbot.module import Module

pattern = re.compile(r"^(?:scrapr|dl)(?:\s+([\s\S]+))?$", re.IGNORECASE)

# cobalt api lokal (docker, 127.0.0.1:9000). Override lewat env COBALT_URL kalau beda.
COBALT_URL = os.environ.get("COBALT_URL", "http://127.0.0.1:9000/").rstrip("/") + "/"

# Deteksi platform dari URL → label tampilan.
PLATFORMS = [
    (r"tiktok\.com|vt\.tiktok", "TikTok"),
    (r"instagram\.com|instagr\.am", "Instagram"),
    (r"facebook\.com|fb\.watch|fb\.com", "Facebook"),
    (r"twitter\.com|x\.com|t\.co", "Twitter/X"),
    (r"reddit\.com|redd\.it", "Reddit"),
    (r"soundcloud\.com", "SoundCloud"),
    (r"pinterest\.|pin\.it", "Pinterest"),
    (r"threads\.net|threads\.com", "Threads"),
    (r"youtube\.com|youtu\.be", "YouTube"),
    (r"spotify\.com", "Spotify"),
    (r"snapchat\.com", "Snapchat"),
    (r"tumblr\.com", "Tumblr"),
    (r"vimeo\.com", "Vimeo"),
    (r"twitch\.tv", "Twitch"),
    (r"bilibili\.com", "Bilibili"),
    (r"dailymotion\.com", "Dailymotion"),
    (r"rutube\.ru", "Rutube"),
    (r"ok\.ru", "OK.ru"),
    (r"loom\.com", "Loom"),
    (r"newgrounds\.com", "Newgrounds"),
    (r"streamable\.com", "Streamable"),
    (r"bluesky\.|bsky\.app", "Bluesky"),
]


def _detect(url: str) -> str | None:
    for rx, label in PLATFORMS:
        if re.search(rx, url, re.IGNORECASE):
            return label
    return None


def _cobalt_post(url: str) -> dict:
    """POST ke cobalt api. Return dict response."""
    body = json.dumps({
        "url": url,
        "videoQuality": "1080",
        "audioFormat": "mp3",
        "filenameStyle": "basic",
    }).encode()
    req = urllib.request.Request(
        COBALT_URL,
        data=body,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


def _download(url: str, dest: str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(262144)
            if not chunk:
                break
            f.write(chunk)
    if not os.path.exists(dest) or os.path.getsize(dest) < 5000:
        raise RuntimeError("file kecil/kosong")


TIKWM_API = "https://www.tikwm.com/api/"


def _tikwm_fetch(url: str, tries: int = 6) -> dict:
    """Fallback TikTok lewat tikwm.com (IP server diblok TikTok langsung).
    tikwm random balikin 403 Cloudflare — retry sampai dapat JSON."""
    body = ("url=" + urllib.parse.quote(url, safe="")).encode()
    last = "tikwm gagal"
    for i in range(tries):
        req = urllib.request.Request(
            TIKWM_API, data=body,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0",
                "Referer": "https://www.tikwm.com/",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                d = json.loads(r.read().decode())
            if d.get("code") == 0 and d.get("data"):
                return d["data"]
            last = d.get("msg") or "tikwm gagal"
            if "parsing" in last.lower():
                raise RuntimeError(last)
        except Exception as e:
            last = str(e)[:100]
        time.sleep(1.5)
    raise RuntimeError(last)


def _tikwm_items(data: dict) -> list[dict]:
    """Ubah hasil tikwm jadi list item ala cobalt (url/type/filename)."""
    items: list[dict] = []
    title = (data.get("title") or "tiktok").strip()
    base = re.sub(r"[^\w\- ]+", "", title)[:60].strip() or "tiktok"
    images = data.get("images") or []
    if images:
        for i, img in enumerate(images[:3]):
            items.append({"url": img, "type": "photo", "filename": f"{base}_{i+1}.jpg"})
        return items
    video = data.get("hdplay") or data.get("play")
    if video:
        if video.startswith("/"):
            video = "https://www.tikwm.com" + video
        items.append({"url": video, "type": "video", "filename": f"{base}.mp4"})
    music = data.get("music")
    if music and len(items) < 3:
        if music.startswith("/"):
            music = "https://www.tikwm.com" + music
        items.append({"url": music, "type": "audio", "filename": f"{base}.mp3"})
    return items


_ERR = {
    "error.api.fetch.fail": "gagal ambil konten (platform nolak / diblok)",
    "error.api.fetch.empty": "konten kosong / butuh login",
    "error.api.fetch.short_link": "short link gak bisa di-resolve",
    "error.api.rate_limit": "kena rate limit cobalt",
    "error.api.auth.key.missing": "cobalt butuh api key",
    "error.content.post.unavailable": "post gak tersedia / dihapus",
    "error.content.post.age": "konten age-restricted",
    "error.content.video.unavailable": "video gak tersedia",
    "error.content.private": "konten privat",
    "error.content.region": "diblok di region server",
}


class Scrapr(Module):
    name = "Scrapr"
    cmds = "scrapr|dl {url}"
    desc = {
        "{url}": "Link sosmed/file — auto detect platform (TikTok, IG, FB, X, Reddit, dll).",
        "e.g.": "dl https://vt.tiktok.com/xxx",
    }

    async def _rich_media(self, event, dest, mtype, title, plat, quality, size_mb) -> bool:
        """Kartu rich: media block + info teks (tanpa table). Return True kalau sukses."""
        try:
            from selfbot import rp
            from pyrogram.types import InputMediaVideo, InputMediaPhoto

            info = [rp.marked(rp.bold("Download Selesai")), "\n",
                title.strip()[:200], "\n",
                f"{plat} • {quality} • {size_mb:.1f} MB",
            ]
            if mtype == "photo":
                media = rp.photo_block(InputMediaPhoto(dest))
            else:
                media = rp.video_block(InputMediaVideo(dest))
            blocks = [
                media,
                rp.divider(),
                rp.para(info),
            ]
            return await self.rich_send(event, blocks, prefix="scrapr")
        except Exception as e:
            self.logger.warning(f"scrapr rich media failed: {e!r}")
            return False

    @handler(filters.regex(pattern), 1)
    async def on_message_out(self, event: Message) -> None:
        query = (pattern.match(str(event.content).strip()).group(1) or "").strip()
        if not query and event.reply_to_message:
            query = (event.reply_to_message.text or event.reply_to_message.caption or "").strip()
        m = re.search(r"https?://\S+", query)
        if not m:
            await self.respond(event, "<code>Usage: dl {url}</code>")
            return
        url = m.group(0)

        plat = _detect(url)
        if not plat:
            await self.respond(event, "<code>Platform gak dikenali.</code>")
            return

        status = await self.respond(event, f"<code>Resolving {html.escape(plat)}...</code>")

        loop = asyncio.get_event_loop()
        items: list[dict] = []
        resp: dict = {}
        try:
            resp = await loop.run_in_executor(None, _cobalt_post, url)
        except Exception as e:
            resp = {"status": "error", "error": {"code": "", "msg": str(e)}}

        st = resp.get("status")
        if st in ("ok", "tunnel", "redirect"):
            items = resp.get("picker") or []
            if not items:
                items = [{"url": resp.get("url"), "type": "video",
                          "filename": resp.get("filename") or "media"}]
        elif plat == "TikTok":
            # TikTok blok IP server (HK) → pakai tikwm
            try:
                with contextlib.suppress(Exception):
                    await status.edit("<code>Resolving TikTok (tikwm)...</code>")
                data = await loop.run_in_executor(None, _tikwm_fetch, url)
                items = _tikwm_items(data)
            except Exception as e:
                with contextlib.suppress(Exception):
                    await status.edit(f"<code>Gagal: {html.escape(str(e)[:160])}</code>")
                return
        if not items:
            code = (resp.get("error") or {}).get("code", "") if isinstance(resp.get("error"), dict) else ""
            reason = _ERR.get(code) or code or st or "unknown"
            with contextlib.suppress(Exception):
                await status.edit(f"<code>Gagal: {html.escape(reason)}</code>")
            return

        items = [i for i in items if i.get("url")][:3]
        if not items:
            with contextlib.suppress(Exception):
                await status.edit("<code>Gak ada media yang bisa diunduh.</code>")
            return

        title = (items[0].get("filename") or "media").rsplit(".", 1)[0]
        with contextlib.suppress(Exception):
            await status.edit(f"<code>Downloading: {html.escape(title[:100])}</code>")

        tmp_dir = tempfile.mkdtemp(prefix="scrapr_")
        sent = 0
        for i, item in enumerate(items):
            durl = item.get("url")
            if not durl:
                continue
            dtype = str(item.get("type", "video")).lower()
            ext = ".mp4" if dtype == "video" else (".mp3" if dtype == "audio" else ".jpg")
            dest = os.path.join(tmp_dir, f"media{i}{ext}")
            try:
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(None, _download, durl, dest)
                size_mb = os.path.getsize(dest) / 1048576
                cap = f"<b>{html.escape(title[:200])}</b>"
                if dtype == "audio":
                    await self.client.app.send_audio(event.chat.id, dest, caption=cap)
                elif dtype in ("image", "photo"):
                    ok = False
                    if sent == 0:
                        ok = await self._rich_media(event, dest, "photo", title, plat, dtype, size_mb)
                    if not ok:
                        await self.client.app.send_photo(event.chat.id, dest, caption=cap)
                else:
                    ok = False
                    if sent == 0:
                        ok = await self._rich_media(event, dest, "video", title, plat, "video", size_mb)
                    if not ok:
                        await self.client.app.send_video(event.chat.id, dest, caption=cap)
                sent += 1
            except Exception as e:
                self.logger.warning(f"scrapr item fail: {e!r}")
                continue
            if sent >= 3:
                break

        with contextlib.suppress(Exception):
            import shutil
            shutil.rmtree(tmp_dir, True)
        if sent:
            with contextlib.suppress(Exception):
                await status.delete()
            with contextlib.suppress(Exception):
                await event.delete()
        else:
            with contextlib.suppress(Exception):
                await status.edit("<code>Semua download gagal.</code>")
