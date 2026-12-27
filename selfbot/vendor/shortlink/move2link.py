#!/usr/bin/env python3
"""Bypass move2link.co lewat API internal siendu (tanpa browser).

Alur: api.move2link.com/<slug> -> 302 ke siendu.com?token=JWT (payload
punya step/max_step) -> buka halaman tugas (artikel) & didiami ~13.5 detik
-> PUT views/track sampai step max_step-1 -> POST views/finalize ->
redirect_url (tujuan asli).

PENTING: server menghitung dwell sendiri. Kalau track/finalize dipanggil
tanpa halaman artikel dibuka dan tanpa jeda, server balas tujuan PLACEHOLDER
(link acak, bukan file yang dimaksud). Karena itu tiap langkah: GET halaman
tugas lalu sleep DWELL sebelum lanjut.
"""

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
CSRF = "f62i45iojk53j53kjqnfa"
API = "https://m2l-api.siendu.com/api/v1"
DWELL = 13.5

HOSTS = {"move2link.co", "www.move2link.co", "api.move2link.com"}


def _jwt_payload(token: str) -> dict:
    part = token.split(".")[1]
    part += "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _call(path: str, body: dict, method: str) -> dict:
    req = urllib.request.Request(
        API + path,
        data=json.dumps(body).encode(),
        method=method,
        headers={
            "User-Agent": UA,
            "Content-Type": "application/json",
            "Origin": "https://siendu.com",
            "Referer": "https://siendu.com/",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} {path}") from None


def _visit(url: str) -> None:
    """Buka halaman tugas (status 404 pun cukup, yang penting request tercatat)."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            resp.read(2048)
    except urllib.error.HTTPError:
        pass
    except Exception:
        pass


def _task_page(payload: dict, token: str) -> str:
    loc = (payload.get("country_code") or "id").lower()
    return (
        f"https://topic.siendu.com/{loc}/random"
        f"?locale={loc}&token={token}&step={payload.get('step', 0)}"
    )


def is_supported(url: str) -> bool:
    try:
        netloc = (urllib.parse.urlparse(url).netloc or "").lower()
        if netloc in HOSTS:
            return True
        return netloc.endswith("siendu.com") and "token=" in (url or "")
    except Exception:
        return False


def resolve(url: str, dwell: float = DWELL) -> str | None:
    """Kembalikan URL tujuan asli, atau None kalau gagal."""
    parsed = urllib.parse.urlparse(url)
    token = urllib.parse.parse_qs(parsed.query).get("token", [None])[0]
    first_page = url if token else None

    if not token:
        segs = [s for s in parsed.path.split("/") if s]
        if not segs:
            raise RuntimeError("slug kosong")
        slug = segs[-1]

        opener = urllib.request.build_opener(_NoRedirect)
        req = urllib.request.Request(
            f"https://api.move2link.com/{slug}", headers={"User-Agent": UA}
        )
        try:
            opener.open(req, timeout=30)
            raise RuntimeError("gak ada redirect dari api.move2link.com")
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")

        if not loc or "link-not-found" in loc:
            raise RuntimeError("shortlink gak ada / expired")

        token = urllib.parse.parse_qs(
            urllib.parse.urlparse(loc).query
        ).get("token", [None])[0]
        if not token:
            raise RuntimeError("token gak ada di redirect")
        first_page = loc

    payload = _jwt_payload(token)
    step = int(payload.get("step", 0))
    max_step = int(payload.get("max_step", 3))

    # halaman tugas pertama wajib dibuka (server cek dwell), baru track
    if first_page:
        _visit(first_page)
    time.sleep(dwell)

    while step < max_step - 1:
        out = _call("/views/track", {
            "token": token, "csrf_token": CSRF, "imps": [],
        }, "PUT")
        token = out["data"]["token"]
        payload = _jwt_payload(token)
        step = int(payload.get("step", step + 1))
        _visit(_task_page(payload, token))
        time.sleep(dwell)

    out = _call("/views/finalize", {
        "token": token, "csrf_token": CSRF, "imps": [],
    }, "POST")
    return out["data"].get("redirect_url")

def _fox_bin() -> str | None:
    import os
    for cand in ("/root/fox/fox", os.path.expanduser("~/.local/bin/fox")):
        if os.path.exists(cand):
            return cand
    return None


def resolve_fox(url: str, timeout: int = 90) -> str | None:
    """Resolve shortlink via Camoufox (anti-detect browser) kalau curl/urllib kena CF.

    Jalanin CLI /root/fox/fox (--dump) lalu ambil URL final dari baris 'URL  :'.
    Nama tetap move2link module tapi ini generik buat shortlink apa pun.
    """
    import os
    import subprocess

    fox = _fox_bin()
    if not fox:
        return None
    env = dict(os.environ)
    env.setdefault("TMPDIR", "/root/fox/tmp")
    env.setdefault("XDG_CACHE_HOME", "/root/.cache")
    try:
        r = subprocess.run([fox, url, "6", "--dump"], capture_output=True,
                           text=True, timeout=timeout, env=env)
    except Exception:
        return None
    final = None
    for line in (r.stdout or "").splitlines():
        if line.startswith("URL"):
            final = line.split(":", 1)[1].strip()
            break
    if not final:
        return None
    if final.rstrip("/") == url.rstrip("/"):
        return None
    if any(k in final for k in ("google.com", "cloudflare.com", "just a moment")):
        return None
    return final
