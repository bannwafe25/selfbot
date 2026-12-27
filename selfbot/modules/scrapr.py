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

# Deteksi platform dari URL → label tampilan.
PLATFORMS = [
    (r"tiktok\.com|vt\.tiktok", "TikTok"),
    (r"instagram\.com|instagr\.am", "Instagram"),
]


def _detect(url: str) -> str | None:
    for rx, label in PLATFORMS:
        if re.search(rx, url, re.IGNORECASE):
            return label
    return None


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


# ───────────────────────── TikTok (tikwm) ─────────────────────────
TIKWM_API = "https://www.tikwm.com/api/"


def _tikwm_fetch(url: str, tries: int = 6) -> dict:
    """TikTok lewat tikwm.com (IP server diblok TikTok langsung).
    tikwm random balikin 403 Cloudflare — retry sampai dapat JSON."""
    body = ("url=" + urllib.parse.quote(url, safe="")).encode()
    last = "tikwm gagal"
    for _ in range(tries):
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
    """Ubah hasil tikwm jadi list item (url/type/filename)."""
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


# ───────────────────────── TikTok (snaptik.app) ─────────────────────────
SNAPTIK_BASE = "https://snaptik.app"
SNAPTIK_SALT = "sn4pt1k_v3r1fy2026"
_SNAPTIK_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def _snaptik_verify(ident: str, payload: str) -> str:
    """Decrypt challenge snaptik (AES-256-CBC, key=sha256(salt:id)) lalu jawab."""
    import base64
    import hashlib

    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    raw = base64.b64decode(payload)
    iv, enc = raw[:16], raw[16:]
    key = hashlib.sha256(f"{SNAPTIK_SALT}:{ident}".encode()).digest()
    dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    ch = json.loads((dec.update(enc) + dec.finalize()).rstrip(b"\0").decode())
    t = ch["t"]
    if t == "b":
        r = ((ch["a"] ^ ch["b"]) >> ch["s"]) & 255
    elif t == "r":
        r = sum(ch["n"]) * 2 + 1
    elif t == "c":
        r = ord(ch["w"][ch["i"]]) * ch["m"]
    elif t == "m":
        r = ((ch["a"] + ch["b"]) % 100) * ch["c"]
    elif t == "n":
        r = ch["a"] * ch["b"] + ch["b"] * ch["c"] + ch["c"] * ch["a"] - ch["a"]
    else:
        raise RuntimeError(f"challenge unknown: {t}")
    return f"{ident}:{r}:{ch['_e']}:{ch['_h']}"


def _snaptik_fetch(url: str, tries: int = 4):
    """TikTok lewat snaptik.app: token → challenge → extract → link unduhan."""
    import http.cookiejar

    import urllib.error

    last = "snaptik gagal"
    for _ in range(tries):
        try:
            cj = http.cookiejar.CookieJar()
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
            op.addheaders = [("User-Agent", _SNAPTIK_UA)]
            op.open(SNAPTIK_BASE + "/en3", timeout=25).read()
            tk = json.loads(op.open(urllib.request.Request(
                SNAPTIK_BASE + "/api/token", data=b"{}",
                headers={"X-Requested-With": "XMLHttpRequest", "Content-Type": "application/json",
                         "Referer": SNAPTIK_BASE + "/en3", "Origin": SNAPTIK_BASE},
            ), timeout=25).read())
            verify = _snaptik_verify(tk["id"], tk["p"])
            res = json.loads(op.open(urllib.request.Request(
                SNAPTIK_BASE + "/api/extract?url=" + urllib.parse.quote(url, safe=""),
                headers={"X-Requested-With": "XMLHttpRequest", "X-Verify": verify,
                         "Referer": SNAPTIK_BASE + "/en3", "Origin": SNAPTIK_BASE,
                         "User-Agent": _SNAPTIK_UA},
            ), timeout=30).read())
            if not res.get("success") or not res.get("data"):
                last = res.get("error") or "snaptik gagal"
                continue
            d = res["data"]
            base = re.sub(r"[^\w\- ]+", "", (d.get("title") or "tiktok"))[:50].strip() or "tiktok"
            items: list[dict] = []
            dl = d.get("downloadUrl")
            if dl:
                if dl.startswith("/"):
                    dl = SNAPTIK_BASE + dl
                items.append({"url": dl, "type": "video", "filename": f"{base}.mp4"})
            # slideshow foto: snaptik kadang kasih list images
            for i, img in enumerate((d.get("images") or [])[:3]):
                u = img.get("url") if isinstance(img, dict) else img
                if u:
                    items.append({"url": u, "type": "photo", "filename": f"{base}_{i+1}.jpg"})
            if items:
                return items[:3]
            last = "snaptik gak kasih link"
        except Exception as e:
            last = str(e)[:120]
            time.sleep(1.5)
    raise RuntimeError(last)


# ───────────────────────── TikTok fallback (ttget) ─────────────────────────
TTGET_API = "https://api.ttget.com/free/tiktok?url="


def _ttget_fetch(url: str) -> dict:
    """Cadangan TikTok kalau tikwm kena Cloudflare (403). Free 5 req/hari per IP."""
    req = urllib.request.Request(
        TTGET_API + urllib.parse.quote(url, safe=""),
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode())
    if not d.get("data"):
        raise RuntimeError(d.get("message") or "ttget kosong")
    return d["data"]


def _ttget_items(d: dict) -> list[dict]:
    """Hasil ttget → list item {url,type,filename}."""
    base = re.sub(r"[^\w\- ]+", "", (d.get("text") or "tiktok"))[:50].strip() or "tiktok"
    items: list[dict] = []
    images = d.get("images") or []
    if images:
        for i, img in enumerate(images[:3]):
            u = img.get("url") if isinstance(img, dict) else img
            if u:
                items.append({"url": u, "type": "photo", "filename": f"{base}_{i+1}.jpg"})
        return items
    video = d.get("video_link_nwm_hd") or d.get("video_link_nwm") or d.get("video_link_wm")
    if video:
        items.append({"url": video, "type": "video", "filename": f"{base}.mp4"})
    mus = d.get("music") or {}
    mu = mus.get("uri") if isinstance(mus, dict) else None
    if mu and len(items) < 3:
        items.append({"url": mu, "type": "audio", "filename": f"{base}.mp3"})
    return items


# ───────────────────────── Instagram (saveinsta) ─────────────────────────
INSTA_BASES = ["https://saveinsta.to", "https://snapinsta.to"]
_INSTA_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36")


def _insta_fetch(url: str) -> list[dict]:
    """Instagram lewat saveinsta.to (tanpa login, jalan dari IP server).
    Return list item {"url","type","filename"}."""
    import http.cookiejar

    last = "instagram gagal"
    for base in INSTA_BASES:
        try:
            cj = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
            opener.addheaders = [("User-Agent", _INSTA_UA), ("Referer", base + "/en")]
            page = opener.open(base + "/en", timeout=25).read().decode("utf-8", "ignore")
            ke = re.search(r'k_exp\s*=\s*["\']([^"\']+)', page)
            kt = re.search(r'k_token\s*=\s*["\']([^"\']+)', page)
            if not ke or not kt:
                continue

            ajax = {"X-Requested-With": "XMLHttpRequest", "Origin": base}

            def post(path: str, data: dict) -> dict:
                body = urllib.parse.urlencode(data).encode()
                req = urllib.request.Request(base + path, data=body, headers=ajax)
                with opener.open(req, timeout=30) as r:
                    return json.loads(r.read().decode())

            tok = post("/api/userverify", {"url": url}).get("token")
            if not tok:
                continue

            res = post("/api/ajaxSearch", {
                "k_exp": ke.group(1), "k_token": kt.group(1),
                "q": url, "t": "media", "lang": "en", "v": "v2",
                "cftoken": tok, "html": "",
            })
            if res.get("status") != "ok":
                last = res.get("mess") or last
                continue
            d = res.get("data") or ""
            if not d:
                last = res.get("mess") or "konten private / gak ketemu"
                continue

            blocks = re.findall(r"<li\b[^>]*>([\s\S]*?)</li>", d) or [d]
            vids: list[str] = []
            imgs: list[str] = []
            for blk in blocks:
                # tiap link ada label (Thumbnail / Video / Image) di teks di dalam <a>
                for href, label in re.findall(
                    r'href=["\'](https://dl\.snapcdn\.app/[^"\']+)["\'][^>]*>((?:(?!</a>).)*)</a>',
                    blk, re.S | re.I,
                ):
                    link = href.replace("&amp;", "&")
                    lab = re.sub(r"<[^>]+>", " ", label).strip().lower()
                    if "video" in lab:
                        vids.append(link)
                    elif "thumbnail" in lab:
                        continue
                    elif "image" in lab or "photo" in lab:
                        imgs.append(link)
            if not vids and not imgs:
                for href in re.findall(r'href=["\'](https://dl\.snapcdn\.app/[^"\']+)["\']', d):
                    imgs.append(href.replace("&amp;", "&"))

            items: list[dict] = []
            for v in vids[:2]:
                items.append({"url": v, "type": "video", "filename": f"ig_{len(items)+1}.mp4"})
            if not items:
                for i in imgs[:3]:
                    items.append({"url": i, "type": "photo", "filename": f"ig_{len(items)+1}.jpg"})
            if items:
                return items[:3]
            last = "gak ada media di hasil saveinsta"
        except Exception as e:
            last = str(e)[:120]
    raise RuntimeError(last)


class Scrapr(Module):
    name = "Scrapr"
    cmds = "scrapr|dl {url}"
    desc = {
        "{url}": "Link TikTok / Instagram — download video, audio, atau foto.",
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
            await self.respond(event, "<code>Cuma TikTok &amp; Instagram yang didukung.</code>")
            return

        status = await self.respond(event, f"<code>Resolving {html.escape(plat)}...</code>")
        loop = asyncio.get_event_loop()

        try:
            if plat == "TikTok":
                items = None
                for label, fn in (("snaptik", _snaptik_fetch),
                                  ("tikwm", lambda u: _tikwm_items(_tikwm_fetch(u))),
                                  ("ttget", lambda u: _ttget_items(_ttget_fetch(u)))):
                    try:
                        with contextlib.suppress(Exception):
                            await status.edit(f"<code>Resolving TikTok ({label})...</code>")
                        items = await loop.run_in_executor(None, fn, url)
                        if items:
                            break
                    except Exception as e:
                        self.logger.warning(f"scrapr tiktok {label} gagal: {e!r}")
                if not items:
                    raise RuntimeError("semua sumber TikTok gagal")
            else:
                items = await loop.run_in_executor(None, _insta_fetch, url)
        except Exception as e:
            with contextlib.suppress(Exception):
                await status.edit(f"<code>Gagal: {html.escape(str(e)[:200])}</code>")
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
                await loop.run_in_executor(None, _download, durl, dest)
                size_mb = os.path.getsize(dest) / 1048576
                cap = f"<b>{html.escape(title[:200])}</b>"
                if dtype == "audio":
                    await self.client.app.send_audio(event.chat.id, dest, caption=cap)
                elif dtype in ("image", "photo"):
                    ok = False
                    if sent == 0:
                        ok = await self._rich_media(event, dest, "photo", title, plat, "photo", size_mb)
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
