"""TDLib sidecar client (ctypes tdjson) untuk selfbot.

Dipake buat kirim/edit kartu rich native TDLib — kurigram cuma bisa kirim,
TDLib bisa edit rich message juga. Auth: phone + code (code dikirim Telegram
ke app Zulpi, terus di-submit via .tdcode).
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import os
import threading

logger = logging.getLogger("TDLib")

LIB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "libtdjson.so"
)
DB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tdlib_db")


class TDLibClient:
    def __init__(self, api_id: int, api_hash: str, phone: str, loop: asyncio.AbstractEventLoop) -> None:
        self.api_id = api_id
        self.api_hash = api_hash
        self.phone = phone
        self.loop = loop
        self._lib = ctypes.CDLL(LIB_PATH)
        self._lib.td_json_client_create.restype = ctypes.c_void_p
        self._lib.td_json_client_create.argtypes = []
        self._lib.td_json_client_send.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self._lib.td_json_client_receive.restype = ctypes.c_char_p
        self._lib.td_json_client_receive.argtypes = [ctypes.c_void_p, ctypes.c_double]
        self._lib.td_json_client_execute.restype = ctypes.c_char_p
        self._lib.td_json_client_execute.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self._lib.td_json_client_destroy.argtypes = [ctypes.c_void_p]

        self._client = self._lib.td_json_client_create()
        self._req_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._updates: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._recv_thread = threading.Thread(target=self._recv_loop, daemon=True, name="tdlib-recv")
        self._recv_thread.start()
        self.ready = asyncio.Event()
        self.auth_state = "?"
        self.me: dict | None = None
        self._send_raw({"@type": "getOption", "name": "version", "@extra": 0})

    # --- low level -------------------------------------------------------
    def _send_raw(self, data: dict) -> int:
        self._req_id += 1
        data["@extra"] = self._req_id
        payload = json.dumps(data).encode()
        self._lib.td_json_client_send(self._client, payload)
        return self._req_id

    def _recv_loop(self) -> None:
        while True:
            raw = self._lib.td_json_client_receive(self._client, 1.0)
            if not raw:
                continue
            try:
                data = json.loads(raw.decode())
            except (ValueError, UnicodeDecodeError):
                continue
            extra = data.get("@extra")
            if isinstance(extra, int) and extra in self._pending:
                fut = self._pending.pop(extra)
                self.loop.call_soon_threadsafe(self._set_result, fut, data)
            else:
                self.loop.call_soon_threadsafe(self._push_update, data)

    def _set_result(self, fut: asyncio.Future, data: dict) -> None:
        if not fut.done():
            fut.set_result(data)

    def _push_update(self, data: dict) -> None:
        try:
            self._updates.put_nowait(data)
        except asyncio.QueueFull:
            pass

    async def request(self, data: dict, timeout: float = 30.0) -> dict:
        req_id = self._send_raw(data)
        fut = self.loop.create_future()
        self._pending[req_id] = fut
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            self._pending.pop(req_id, None)
            return {"@type": "error", "message": "timeout"}

    def execute(self, data: dict) -> dict | None:
        raw = self._lib.td_json_client_execute(self._client, json.dumps(data).encode())
        return json.loads(raw.decode()) if raw else None

    # --- updates / auth --------------------------------------------------
    async def pump(self) -> None:
        """Proses update dari TDLib (dipanggil periodik oleh module)."""
        while not self._updates.empty():
            data = self._updates.get_nowait()
            await self._handle(data)

    async def _handle(self, data: dict) -> None:
        t = data.get("@type", "")
        if t == "updateAuthorizationState":
            state = (data.get("authorization_state") or {}).get("@type", "?")
            self.auth_state = state
            logger.info(f"TDLib auth state: {state}")
            if state == "authorizationStateWaitTdlibParameters":
                await self.request({
                    "@type": "setTdlibParameters",
                    "database_directory": DB_DIR,
                    "files_directory": os.path.join(DB_DIR, "files"),
                    "database_encryption_key": "",
                    "use_message_database": True,
                    "use_secret_chats": False,
                    "api_id": self.api_id,
                    "api_hash": self.api_hash,
                    "system_language_code": "en",
                    "device_model": "Selfbot",
                    "application_version": "1.0",
                })
            elif state == "authorizationStateWaitCode":
                if self.phone:
                    await self.request({
                        "@type": "setAuthenticationPhoneNumber",
                        "phone_number": self.phone,
                        "allow_flash_call": False,
                    })
            elif state == "authorizationStateWaitPassword":
                logger.info("TDLib butuh password 2FA — submit via .tdpass <password>")
            elif state == "authorizationStateReady":
                self.ready.set()
                await self.load_me()
        elif t == "updateOption" and data.get("name") == "my_id":
            pass

    async def load_me(self) -> None:
        res = await self.request({"@type": "getMe"})
        if res.get("@type") == "user":
            self.me = res
            logger.info(f"TDLib logged in: {res.get('first_name')} id={res.get('id')}")

    # --- auth actions ----------------------------------------------------
    async def login(self, phone: str | None = None) -> str:
        if phone:
            self.phone = phone
        res = await self.request({"@type": "getAuthorizationState"})
        state = (res.get("authorization_state") or {}).get("@type", "?")
        if state == "authorizationStateWaitCode" and self.phone:
            await self.request({"@type": "setAuthenticationPhoneNumber", "phone_number": self.phone})
            return "Kode dikirim ke Telegram lu — cek app, terus `.tdcode <kode>`"
        if state == "authorizationStateReady":
            return "TDLib udah login ✅"
        if state == "authorizationStateWaitPhoneNumber":
            return "Kirim `.tdauth <nomor>` (format 62xxx)"
        return f"State: {state}"

    async def submit_code(self, code: str) -> str:
        res = await self.request({"@type": "checkAuthenticationCode", "code": code})
        if res.get("@type") == "error":
            return f"Gagal: {res.get('message')}"
        return "Kode diterima ✅ (kalau ada 2FA: `.tdpass <password>`)"

    async def submit_password(self, password: str) -> str:
        res = await self.request({"@type": "checkAuthenticationPassword", "password": password})
        if res.get("@type") == "error":
            return f"Gagal: {res.get('message')}"
        return "Login TDLib sukses 🎉"

    # --- rich helpers ----------------------------------------------------
    async def send_rich(self, chat_id: int, html: str) -> dict:
        return await self.request({
            "@type": "sendMessage",
            "chat_id": chat_id,
            "input_message_content": {
                "@type": "inputMessageRichMessage",
                "message": {"@type": "inputRichMessage", "source": {"@type": "richMessageSourceHtml", "text": html}},
            },
        })

    async def edit_rich(self, chat_id: int, message_id: int, html: str) -> dict:
        return await self.request({
            "@type": "editMessageText",
            "chat_id": chat_id,
            "message_id": message_id,
            "input_message_content": {
                "@type": "inputMessageRichMessage",
                "message": {"@type": "inputRichMessage", "source": {"@type": "richMessageSourceHtml", "text": html}},
            },
        })


_client: TDLibClient | None = None


def get_client() -> TDLibClient | None:
    return _client


def ensure_client(api_id: int, api_hash: str, phone: str, loop: asyncio.AbstractEventLoop) -> TDLibClient:
    global _client
    if _client is None:
        os.makedirs(DB_DIR, exist_ok=True)
        _client = TDLibClient(api_id, api_hash, phone, loop)
    return _client
