"""Client YouTube pakai infrastruktur sendiri.

- Autoplay: engine ytmusic lokal (``YTM_URL``) endpoint ``/next`` — parse
  ``playlistPanelVideoRenderer`` jadi daftar track.
- Download: yt-dlp lokal (cookies anti bot-check), caching per video id.
  Tidak ada API pihak ketiga (ShrutiAPI dkk dibuang).
"""

import asyncio
import os

import aiohttp

BASE = os.getenv("YTM_URL", "http://127.0.0.1:8100")
API_KEY = os.getenv("YTM_API_KEY", "")
HEADERS = {"X-API-Key": API_KEY, "User-Agent": "selfbot"}

# Engine download cepat (ytmusic-bridge, port 8787) — yt-dlp + cache.
BRIDGE_URL = os.getenv("BRIDGE_URL", "http://127.0.0.1:8787")

AUTOPLAY_TIMEOUT = 20

VIDEO_ID_RE = None  # (tak dipakai; parsing manual cukup)


def _env_dir(name: str) -> str:
    value = os.environ.get(name, "").strip()
    return os.path.abspath(os.path.expanduser(value)) if value else ""


AUDIO_DOWNLOAD_PATH = _env_dir("AUDIO_DOWNLOAD_PATH")
VIDEO_DOWNLOAD_PATH = _env_dir("VIDEO_DOWNLOAD_PATH")


def vid_id(link: str) -> str:
    """Video id dari URL atau id langsung."""
    if "v=" in link:
        return link.split("v=")[-1].split("&")[0]
    if "youtu.be/" in link:
        return link.split("youtu.be/")[-1].split("?")[0]
    return link


def time_to_seconds(time) -> int:
    parts = str(time).split(":")
    try:
        return sum(int(x) * 60 ** i for i, x in enumerate(reversed(parts)))
    except ValueError:
        return 0


def _find_external(directory: str, video_id: str, extensions) -> str | None:
    if not directory:
        return None
    for ext in extensions:
        path = os.path.join(directory, f"{video_id}.{ext}")
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    return None


def _find_mix_id(data: dict) -> str | None:
    """PlaylistId mix (RDAMVM...) dari automixPlaylistVideoRenderer."""
    if isinstance(data, dict):
        if "automixPlaylistVideoRenderer" in data:
            try:
                ep = data["automixPlaylistVideoRenderer"]["navigationEndpoint"][
                    "watchPlaylistEndpoint"]
                return ep.get("playlistId")
            except KeyError:
                return None
        for v in data.values():
            found = _find_mix_id(v)
            if found:
                return found
    elif isinstance(data, list):
        for v in data:
            found = _find_mix_id(v)
            if found:
                return found
    return None


async def _next_json(sess: aiohttp.ClientSession, params: dict) -> dict | None:
    async with sess.get(f"{BASE}/next", params=params, headers=HEADERS) as r:
        if r.status != 200:
            return None
        return await r.json(content_type=None)


async def get_autoplay(video_id: str, limit: int = 5, timeout: int = AUTOPLAY_TIMEOUT) -> list:
    """Track lanjutan (mix/radio) dari engine ytmusic. [] kalau gagal.

    Dua langkah: /next?v= buat ambil playlistId mix (RDAMVM...), lalu
    /next?v=&list= buat ambil isi mix-nya (playlistPanelVideoRenderer).
    """
    video_id = vid_id(video_id)
    if not video_id or len(video_id) < 3:
        return []
    # Engine ytmusic sudah dihapus — autoplay dimatikan (selalu []).
    return []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as sess:
            data = await _next_json(sess, {"v": video_id})
            mix_id = _find_mix_id(data or {})
            if not mix_id:
                return []
            data = await _next_json(sess, {"v": video_id, "list": mix_id})
    except Exception:
        return []
    if not data:
        return []

    tracks = []

    def _track(it):
        vid = it.get("videoId")
        if not vid or vid == video_id:
            return
        title = "".join(r.get("text", "") for r in it.get("title", {}).get("runs", []))
        dur = it.get("lengthText", {}).get("simpleText", "")
        thumb = it.get("thumbnail", {}).get("thumbnails", [{}])[-1].get("url", "")
        tracks.append({
            "vidid": vid,
            "title": title or "?",
            "author": "".join(
                r.get("text", "") for r in it.get("shortBylineText", {}).get("runs", [])
            ) or "-",
            "duration_min": dur or "-",
            "duration_sec": time_to_seconds(dur),
            "thumb": thumb or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        })

    def _walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "playlistPanelVideoRenderer" and isinstance(v, dict):
                    _track(v)
                else:
                    _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    _walk(data.get("contents", {}))
    return tracks[:limit]


def bridge_download_sync(vid: str, video: bool, timeout: int = 180) -> str | None:
    """Download via ytmusic-bridge (port 8787) — cepat + cache + singleflight.

    Return path file hasil, atau None kalau bridge gak ada / gagal.
    Dipanggil dari thread (sync), jadi pakai urllib standar.
    """
    import json as _json
    import urllib.request

    try:
        payload = _json.dumps({"video_id": vid, "format": "mp4" if video else "opus"}).encode()
        req = urllib.request.Request(
            f"{BRIDGE_URL}/download?mode=json", data=payload,
            headers={"X-API-Key": API_KEY, "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            meta = _json.loads(r.read().decode())
        furl = meta.get("file_url")
        if not furl:
            return None
        ext = "mp4" if video else "opus"
        dest = os.path.join(DOWNLOAD_DIR, f"{vid}.{ext}")
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        req2 = urllib.request.Request(f"{BRIDGE_URL}{furl}", headers={"X-API-Key": API_KEY})
        with urllib.request.urlopen(req2, timeout=timeout) as r, open(dest, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
        if os.path.getsize(dest) > 10000:
            return dest
        os.remove(dest)
        return None
    except Exception:
        return None


def _download(vid: str, video: bool) -> tuple:
    """Urutan: bridge (cepat, cached) → yt-dlp lokal. → (path, True)/(None, False)."""
    dest = bridge_download_sync(vid, video)
    if dest:
        return dest, True
    from selfbot.modules.music import _download as _dl

    return _dl(vid, video)


async def download_song(link: str) -> str | None:
    vid = vid_id(link)
    found = _find_external(AUDIO_DOWNLOAD_PATH, vid, ("m4a", "mp3", "webm"))
    if found:
        return found
    try:
        path, _ = await asyncio.to_thread(_download, vid, False)
        return path
    except Exception:
        return None


async def download_video(link: str) -> str | None:
    vid = vid_id(link)
    found = _find_external(VIDEO_DOWNLOAD_PATH, vid, ("mp4", "mkv", "webm"))
    if found:
        return found
    try:
        path, _ = await asyncio.to_thread(_download, vid, True)
        return path
    except Exception:
        return None
