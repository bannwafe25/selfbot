#!/usr/bin/env python3
"""Bypass move2link.co lewat API internal siendu (tanpa browser).

Alur: api.move2link.com/<slug> -> 302 ke siendu.com?token=JWT (payload
punya step/max_step) -> PUT views/track sampai step max_step-1 ->
POST views/finalize -> redirect_url (tujuan asli).
"""

import base64
import json
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
CSRF = "f62i45iojk53j53kjqnfa"
TRACK = "https://m2l-api.siendu.com/api/v1/views/track"
FINAL = "https://m2l-api.siendu.com/api/v1/views/finalize"
IMPS = [1200, 1500, 1800]

HOSTS = {"move2link.co", "www.move2link.co", "api.move2link.com"}


def _jwt_payload(token: str) -> dict:
    part = token.split(".")[1]
    part += "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _call(url: str, body: dict, method: str) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        method=method,
        headers={"User-Agent": UA, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} {url.rsplit('/', 1)[-1]}") from None


def is_supported(url: str) -> bool:
    try:
        netloc = (urllib.parse.urlparse(url).netloc or "").lower()
        if netloc in HOSTS:
            return True
        return netloc.endswith("siendu.com") and "token=" in (url or "")
    except Exception:
        return False


def resolve(url: str) -> str | None:
    """Kembalikan URL tujuan asli, atau None kalau gagal."""
    parsed = urllib.parse.urlparse(url)
    token = urllib.parse.parse_qs(parsed.query).get("token", [None])[0]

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

    payload = _jwt_payload(token)
    step = int(payload.get("step", 0))
    max_step = int(payload.get("max_step", 3))

    while step < max_step - 1:
        out = _call(TRACK, {"token": token, "csrf_token": CSRF, "imps": IMPS}, "PUT")
        token = out["data"]["token"]
        step += 1

    out = _call(FINAL, {"token": token, "csrf_token": CSRF, "imps": IMPS}, "POST")
    return out["data"].get("redirect_url")
