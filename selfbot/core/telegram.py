import abc
import asyncio
import contextlib
import functools
import signal

from pyrogram import Client
from pyrogram import filters as flt
from pyrogram.enums import ChatAction, ClientPlatform, ParseMode
from pyrogram.errors import (
    FloodWait,
    MessageDeleteForbidden,
    PeerIdInvalid,
    RPCError,
    UserIsBlocked,
)
from pyrogram.handlers import (
    CallbackQueryHandler,
    ChosenInlineResultHandler,
    InlineQueryHandler,
    MessageHandler,
)
from pyrogram.raw.types import (
    UpdateBotInlineQuery,
    UpdateBotInlineSend,
    UpdateInlineBotCallbackQuery,
    UpdateNewChannelMessage,
    UpdateNewMessage,
)
from pyrogram.types import (
    ChatPrivileges,
    KeyboardButton,
    KeyboardButtonRequestChat,
    KeyboardButtonRequestUsers,
    LinkPreviewOptions,
    ReplyKeyboardMarkup,
    Update,
)

from selfbot import __version__
from selfbot.storage import MongoStorage


class Telegram(abc.ABC):
    def __init__(self, **kwargs) -> None:
        self.app = None
        self.bot = None
        self.handlers = {}
        self.__idle__ = None
        super().__init__(**kwargs)

    async def run(self) -> None:
        if self.__idle__ and not self.__idle__.is_set():
            raise RuntimeError(f"{self.__class__.__name__} Running")

        await self.initdb()
        cursor = self.db.restart_msgs.find()
        rows = []
        async for row in cursor:
            rows.append(row)
        self.logger.info(f"Starting {self.__class__.__name__}...")
        try:
            await self.start()
            for row in rows:
                name, chat_id, message_id = (
                    row["name"],
                    row["chat_id"],
                    row["message_id"],
                )
                if name == "app":
                    await self.app.delete_messages(chat_id, message_id)
                elif name == "bot":
                    with contextlib.suppress(MessageDeleteForbidden):
                        await self.bot.delete_messages(chat_id, message_id)

                await self.db.restart_msgs.delete_one({"name": name})

            rkm = ReplyKeyboardMarkup(
                [
                    [
                        KeyboardButton(
                            "Owned Groups",
                            request_chat=KeyboardButtonRequestChat(
                                button_id=10, chat_is_channel=False, chat_is_created=True
                            ),
                        ),
                        KeyboardButton(
                            "Owned Channels",
                            request_chat=KeyboardButtonRequestChat(
                                button_id=11, chat_is_channel=True, chat_is_created=True
                            ),
                        ),
                    ],
                    [
                        KeyboardButton(
                            "Admin Groups",
                            request_chat=KeyboardButtonRequestChat(
                                button_id=20,
                                chat_is_channel=False,
                                chat_is_created=False,
                                user_administrator_rights=ChatPrivileges(),
                            ),
                        ),
                        KeyboardButton(
                            "Admin Channels",
                            request_chat=KeyboardButtonRequestChat(
                                button_id=21,
                                chat_is_channel=True,
                                chat_is_created=False,
                                user_administrator_rights=ChatPrivileges(),
                            ),
                        ),
                    ],
                    [
                        KeyboardButton(
                            "Peer Groups",
                            request_chat=KeyboardButtonRequestChat(
                                button_id=30, chat_is_channel=False
                            ),
                        ),
                        KeyboardButton(
                            "Peer Channels",
                            request_chat=KeyboardButtonRequestChat(
                                button_id=31, chat_is_channel=True
                            ),
                        ),
                    ],
                    [
                        KeyboardButton(
                            "Peer Users & Peer Bots",
                            request_users=KeyboardButtonRequestUsers(button_id=40),
                        )
                    ],
                ],
                is_persistent=True,
                resize_keyboard=True,
                placeholder=f"Selfbot {__version__}",
            )
            new = await self.bot.send_sticker(
                self.app.me.id,
                self.config["STICKER_FILE_ID"],
                disable_notification=True,
                reply_markup=rkm,
            )
            await self.db.restart_msgs.update_one(
                {"name": "bot"},
                {"$set": {"chat_id": new.chat.id, "message_id": new.id}},
                upsert=True
            )
        except Exception as e:
            self.logger.error(f"{e.__class__.__name__}: {e}")
            raise

        self.logger.info(f"{self.__class__.__name__} Started")
        await self.idle()

    async def start(self) -> None:
        if self.__idle__ and not self.__idle__.is_set():
            raise RuntimeError(f"{self.__class__.__name__} Started")

        self.app = self.build("app")  # full parsers: fix updates loop mati
        try:
            await self.app.start()
        except RPCError as e:
            if isinstance(e, FloodWait):
                self.logger.warning(f"{e.__class__.__name__}: {e}")
            else:
                self.logger.error(f"{e.__class__.__name__}: {e}")
                await self.app.storage.delete()

            raise

        self.bot = self.build(
            "bot",
            updates=(
                UpdateBotInlineQuery,
                UpdateBotInlineSend,
                UpdateInlineBotCallbackQuery,
                UpdateNewMessage,
            ),
            bot_token=self.config.get("BOT_TOKEN"),
        )
        try:
            await self.bot.start()
        except RPCError as e:
            if isinstance(e, FloodWait):
                self.logger.warning(f"{e.__class__.__name__}: {e}")
            else:
                self.logger.error(f"{e.__class__.__name__}: {e}")
                await self.bot.storage.delete()

            raise

        # Client assistant (untuk music/voice call) — opsional:
        # pakai string session dari DB kalau ada
        self.assistant = None
        try:
            kv = await self.db.kv_store.find_one(
                {"_id": "assistant_session_string"}
            )
            # Assistant harus akun BERBEDA dari app (konflik updates kalau sama)
            if kv and kv.get("value"):
                self.assistant = Client(
                    name="assistant",
                    api_id=31019298,
                    api_hash="f80a208b8cd4709c30c26ceacae9e1be",
                    app_version="2.2 K",
                    device_model="Chrome 143",
                    workdir="./selfbot/",
                    parse_mode=ParseMode.HTML,
                    sleep_threshold=25,
                    client_platform=ClientPlatform.ANDROID,
                    session_string=kv["value"],
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
                await self.assistant.start()
                self.logger.info(
                    f"Assistant ready: {self.assistant.me.first_name} "
                    f"(id {self.assistant.me.id})"
                )
        except RPCError as e:
            self.logger.warning(f"Assistant gagal start: {e.__class__.__name__}: {e}")
            self.assistant = None

        # Client premium (akun kedua yang bisa pake command selfbot)
        self.premium = None
        try:
            kv = await self.db.kv_store.find_one(
                {"_id": "premium_session_string"}
            )
            if kv and kv.get("value"):
                self.premium = Client(
                    name="premium",
                    api_id=31019298,
                    api_hash="f80a208b8cd4709c30c26ceacae9e1be",
                    app_version="2.2 K",
                    device_model="Chrome 143",
                    workdir="./selfbot/",
                    parse_mode=ParseMode.HTML,
                    sleep_threshold=25,
                    client_platform=ClientPlatform.ANDROID,
                    session_string=kv["value"],
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
                await self.premium.start()
                self.logger.info(
                    f"Premium ready: {self.premium.me.first_name} "
                    f"(id {self.premium.me.id})"
                )
        except RPCError as e:
            self.logger.warning(f"Premium gagal start: {e.__class__.__name__}: {e}")
            self.premium = None

        self.config.pop("BOT_TOKEN", None)
        await asyncio.gather(
            self.app.resolve_peer(self.bot.me.username), asyncio.to_thread(self.loads)
        )
        try:
            await self.bot.send_chat_action(self.app.me.id, ChatAction.TYPING)
        except PeerIdInvalid:
            msg = await self.app.send_message(self.bot.me.id, "/start")
            await msg.delete()
        except UserIsBlocked:
            await self.app.unblock_user(self.bot.me.id)

        await self.dispatch("starting")
        asyncio.create_task(self.dispatch("started"))

    async def idle(self) -> None:
        if self.__idle__ and not self.__idle__.is_set():
            raise RuntimeError(f"{self.__class__.__name__} Idling")

        signames = (signal.SIGINT, signal.SIGTERM, signal.SIGABRT)

        def sighandler(signum: int) -> None:
            if self.__idle__:
                self.__idle__.set()

        for signame in signames:
            self.loop.add_signal_handler(
                signame, functools.partial(sighandler, signame)
            )

        self.__idle__ = asyncio.Event()
        try:
            await self.__idle__.wait()
        finally:
            for signame in signames:
                with contextlib.suppress(Exception):
                    self.loop.remove_signal_handler(signame)

    def updates(self) -> None:
        fltapp = flt.user(self.app.me.id)
        # Inline (query/result/callback): terima siapa saja — tombol kartu
        # harus bisa dipencet semua orang
        flt_inline = None
        events = {
            self.app.name: (self.app, MessageHandler, flt.incoming, -1),
            "message_in": (
                self.app,
                MessageHandler,
                (flt.mentioned | (flt.incoming & flt.private))
                & (~flt.me & ~flt.bot & ~flt.via_bot & ~flt.service),
                -1,
            ),
            "message_out": (
                self.app,
                MessageHandler,
                (flt.me & (flt.text | flt.caption)) & ~flt.via_bot,
                -1,
            ),
            self.bot.name: (self.bot, MessageHandler, flt.incoming, -1),
            "message_bot": (self.bot, MessageHandler, fltapp, -1),
            "inline_query": (self.bot, InlineQueryHandler, flt_inline, -1),
            "inline_result": (self.bot, ChosenInlineResultHandler, flt_inline, -1),
            "inline_callback": (self.bot, CallbackQueryHandler, flt_inline, -1),
        }
        if self.assistant:
            events["message_assistant_out"] = (
                self.assistant,
                MessageHandler,
                (flt.me & (flt.text | flt.caption)) & ~flt.via_bot,
                -1,
            )
        if self.premium:
            events["message_premium_out"] = (
                self.premium,
                MessageHandler,
                (flt.me & (flt.text | flt.caption)) & ~flt.via_bot,
                -1,
            )
            # Callback tombol di pesan yang dikirim akun prem -> listener
            # inline_callback yang sama (key lain, dispatch tetap inline_callback)
            events["callback_premium"] = (
                self.premium,
                CallbackQueryHandler,
                flt_inline,
                -1,
                "inline_callback",
            )
        for name, ev in events.items():
            client, handler, filters, group = ev[:4]
            bound = ev[4] if len(ev) > 4 else name
            if name in self.handlers:
                client.remove_handler(*self.handlers.pop(name))

            if name in self.listeners and self.listeners[name]:

                async def callback(_, event: Update, bound=bound) -> None:
                    asyncio.create_task(self.dispatch(bound, event))

                dispatcher = (handler(callback, filters), group)
                try:
                    client.add_handler(*dispatcher)
                finally:
                    self.handlers[name] = dispatcher

    def build(self, name: str, updates: tuple = (), *args, **kwargs) -> Client:
        client = Client(
            name=name,
            api_id=31019298,
            api_hash="f80a208b8cd4709c30c26ceacae9e1be",
            app_version="2.2 K",
            device_model="Chrome 143",
            workdir="./selfbot/",
            parse_mode=ParseMode.HTML,
            sleep_threshold=25,
            max_concurrent_transmissions=5,
            max_message_cache_size=100,
            client_platform=ClientPlatform.ANDROID,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
            storage_engine=MongoStorage(name, self.db),
            *args,
            **kwargs,
        )
        if updates:
            client.dispatcher.update_parsers = {
                k: v
                for k, v in client.dispatcher.update_parsers.items()
                if k in updates
            }
            client.workers = len(client.dispatcher.update_parsers)

        return client
