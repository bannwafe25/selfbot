import contextlib
import datetime
import html
import os
import random
import re
from urllib.parse import quote, unquote

from pyrogram import filters
from pyrogram.errors import RPCError
from pyrogram.types import (
    CallbackQuery,
    InlineQuery,
    InlineQueryResultAnimation,
    InlineQueryResultPhoto,
    InputMediaAnimation,
    InputMediaPhoto,
    Message,
    ReplyParameters,
)

from selfbot.listener import handler, reply
from selfbot.module import Module


class AnimePic(Module):
    name = "AnimePic"

    _SLIDESHOW_MAX = 10  # jumlah gambar dalam 1 slideshow

    # ── Tag lists (yande.re SFW + NSFW)






    yandere_tags = ["yande", "yandere", "blue_archive", "genshin_impact",
                    "honkai_star_rail", "idolmaster", "fate", "kancolle"]

    # NSFW (yande.re — rating:e)
    yandere_nsfw_tags = [
        "nsfw", "sex", "nipples", "pussy", "uncensored", "cum", "nude",
        "huge_breasts", "stockings", "yuri", "nakadashi", "penis",
        "pantsu", "nopan", "breasts", "nipple", "no_bra", "open_shirt",
        "pussy_juice", "anal",
    ]
    yandere_nsfw_extra = {
        "nsfw": None,  # rating:e order:random
    }







    tags = sorted(set(yandere_tags + yandere_nsfw_tags))

    msg_pattern = re.compile(
        rf"^(?:\.?(?:pic)?tags|({'|'.join(re.escape(t) for t in tags)})|moe\s+(.+))$",
        re.IGNORECASE,
    )
    cb_pattern = re.compile(r"^animepic/next/(.+)$")
    tags_list_pattern = re.compile(r"^\.?(?:pic)?tags$", re.IGNORECASE)

    cmds = f"{', '.join(tags)} | tags"
    desc = {
        "Info": "Kirim gambar anime NSFW (rich inline + slideshow).",
        "tags": "Lihat daftar semua tag NSFW yang bisa dipakai.",
        "e.g.": "hentai | nsfw | yuri | tags",
    }


    # ── API routing registry (list_attr, method_name, pass_moe_tag) ───────────
    _API_REGISTRY = (
        ("yandere_tags",      "_get_from_yandere",      False),
        ("yandere_nsfw_tags", "_get_from_gelbooru_nsfw", False),
        ("yandere_nsfw_tags", "_get_from_yandere_nsfw", False),
        ("yandere_nsfw_tags", "_get_from_nekos_nsfw", False),
    )

    # ── Handlers ─────────────────────────────────────────────────────────────

    @handler(filters.regex(msg_pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        if self.tags_list_pattern.match(str(event.content or "").strip()):
            await self.respond(
                event,
                "<b>AnimePic — Daftar Tag NSFW</b>\n\n"
                "<code>" + html.escape(", ".join(self.tags)) + "</code>\n\n"
                "<b>Cara pakai:</b> ketik tag-nya doang lalu kirim.\n"
                "<b>Contoh:</b> <code>hentai</code>",
                reply=True,
            )
            return
        await self._safe_respond(event, "<code>...</code>")
        now = datetime.datetime.now(datetime.UTC)
        try:
            query = str(event.content or "").strip()
            tag, moe_tag = self.parse_query(query)
            reply_params = ReplyParameters(message_id=event.reply_to_message_id or event.id)
            res = await event._client.get_inline_bot_results(
                self.client.bot.me.id, query
            )
            if not res.results:
                await self._safe_respond(event, "<code>The bot returned no results.</code>")
                return

            try:
                await event.reply_inline_bot_result(
                    res.query_id, res.results[0].id,
                )
            except Exception as inline_err:
                err_str = str(inline_err).upper()
                if "WEBPAGE_MEDIA_EMPTY" not in err_str and "WEBPAGE_CURL_FAILED" not in err_str:
                    raise

                result = await self.get_image_url(tag, moe_tag)
                if not result:
                    raise inline_err

                caption = self.build_caption(self.fmtsec(now), *result[1:])
                if self._is_gif_url(result[0]):
                    await event.reply_animation(
                        animation=result[0], caption=caption,
                        reply_parameters=reply_params,
                    )
                else:
                    await event.reply_photo(
                        photo=result[0], caption=caption,
                        reply_parameters=reply_params,
                    )

            with contextlib.suppress(Exception):
                await event.delete()
        except Exception as e:
            await self._safe_respond(event, f"<code>{html.escape(str(e))}</code>")

    @handler(filters.regex(msg_pattern), 2)
    async def on_inline_query(self, event: InlineQuery) -> None:
        query = str(event.query or "").strip()
        tag, moe_tag = self.parse_query(query)
        self.logger.info(f"animepic inline: query={query!r} tag={tag!r}")
        try:
            from pyrogram.raw.types import (
                InputBotInlineMessageRichMessage,
                InputBotInlineResult,
            )

            now = datetime.datetime.now(datetime.UTC)
            result = await self.get_image_url(tag, moe_tag)
            if not result:
                self.logger.warning(f"animepic fetch None: tag={tag!r}")
                await event.answer([], cache_time=0)
                return

            caption = self.build_caption(self.fmtsec(now), *result[1:])

            # ── Full rich: foto/GIF + caption + tombol dalam SATU kartu ──
            bot = self.client.bot
            from pyrogram.raw import functions as rawfn
            from pyrogram.types import (
                InputRichBlockAnimation,
                InputRichBlockButtons,
                InputRichBlockParagraph,
                InputRichBlockPhoto,
                InputRichBlockSlideshow,
                InputRichMessage,
                RichMessageButton,
                RichTextBold,
            )
            from pyrogram.enums import ButtonStyle

            try:
                if self._is_gif_url(result[0]):
                    media_block = InputRichBlockAnimation(
                        animation=InputMediaAnimation(result[0])
                    )
                else:
                    # Slideshow: 3 foto dalam satu blok geser
                    multi = await self.get_image_urls(tag, moe_tag, self._SLIDESHOW_MAX)
                    urls = [result[0]] + [r[0] for r in multi if r[0] != result[0]]
                    urls = urls[:self._SLIDESHOW_MAX]
                    if len(urls) > 1:
                        media_block = InputRichBlockSlideshow(
                            blocks=[
                                InputRichBlockPhoto(photo=InputMediaPhoto(u))
                                for u in urls
                            ]
                        )
                    else:
                        media_block = InputRichBlockPhoto(
                            photo=InputMediaPhoto(result[0])
                        )
                rich = InputRichMessage(
                    blocks=[
                        media_block,
                        InputRichBlockParagraph(
                            text=self.build_caption_rich(
                                self.fmtsec(now), *result[1:]
                            )
                        ),
                        InputRichBlockButtons(
                            [
                                RichMessageButton(
                                    text=RichTextBold(" Refresh"),
                                    style=ButtonStyle.SUCCESS,
                                    callback_data=(
                                        f"animepic/next/"
                                        f"{self.build_callback_payload(tag, moe_tag)}"
                                    ).encode(),
                                ),
                                RichMessageButton(
                                    text=RichTextBold(" Tutup"),
                                    style=ButtonStyle.DANGER,
                                    callback_data=b"0",
                                ),
                            ]
                        ),
                    ]
                )
                rich_raw = await rich.write(client=bot, chat_id=bot.me.id)
                # Jawab inline query via SetInlineBotResults (bot) — pakai
                # query_id dari UpdateBotInlineQuery yang asli (event.id),
                # secepat mungkin setelah render selesai.
                try:
                    await bot.invoke(
                        rawfn.messages.SetInlineBotResults(
                            query_id=int(event.id),
                            results=[
                                InputBotInlineResult(
                                    id=str(event.id),
                                    type="article",
                                    title=f"AnimePic — {tag}",
                                    send_message=InputBotInlineMessageRichMessage(
                                        rich_message=rich_raw,
                                    ),
                                )
                            ],
                            cache_time=0,
                        ),
                    )
                except RPCError as e:
                    if "QUERY_ID_INVALID" in str(e):
                        self.logger.info("animepic inline query expired — skipped")
                        return
                    if "WEBPAGE_CURL_FAILED" in str(e):
                        # URL gambar ditolak Telegram → retry 1 gambar (URL pertama)
                        self.logger.warning(
                            "animepic slideshow URL gagal — retry single photo"
                        )
                        rich2 = InputRichMessage(
                            blocks=[
                                InputRichBlockPhoto(
                                    photo=InputMediaPhoto(result[0])
                                ),
                                InputRichBlockParagraph(
                                    text=self.build_caption_rich(
                                        self.fmtsec(now), *result[1:]
                                    )
                                ),
                            ]
                        )
                        rich_raw2 = await rich2.write(client=bot, chat_id=bot.me.id)
                        await bot.invoke(
                            rawfn.messages.SetInlineBotResults(
                                query_id=int(event.id),
                                results=[
                                    InputBotInlineResult(
                                        id=str(event.id),
                                        type="article",
                                        title=f"AnimePic — {tag}",
                                        send_message=InputBotInlineMessageRichMessage(
                                            rich_message=rich_raw2,
                                        ),
                                    )
                                ],
                                cache_time=0,
                            ),
                        )
                        return
                    raise
                return
            except Exception as rich_err:
                self.logger.warning(
                    f"animepic rich inline failed: {rich_err!r}"
                )

            kb = self.build_keyboard(tag, moe_tag)
            if self._is_gif_url(result[0]):
                inline_result = InlineQueryResultAnimation(
                    animation_url=result[0], caption=caption, reply_markup=kb,
                )
            else:
                inline_result = InlineQueryResultPhoto(
                    photo_url=result[0], caption=caption, reply_markup=kb,
                )

            await event.answer([inline_result], cache_time=0)
        except Exception:
            await event.answer([], cache_time=0)

    @handler(filters.regex(cb_pattern), 4)
    async def on_inline_callback(self, event: CallbackQuery) -> None:
        (payload,) = event.matches[0].groups()
        try:
            await event.answer("Refreshing...")
            now = datetime.datetime.now(datetime.UTC)
            tag, moe_tag = self.parse_callback_payload(payload)
            result = await self.get_image_url(tag, moe_tag)
            if not result:
                await event.answer("Failed to get a new image.", show_alert=True)
                return

            caption = self.build_caption(self.fmtsec(now), *result[1:])

            # Jalur rich: rebuild kartu penuh lalu edit inline message
            bot = self.client.bot
            from pyrogram.raw import functions as rawfn
            from pyrogram.types import (
                InputRichBlockAnimation,
                InputRichBlockButtons,
                InputRichBlockParagraph,
                InputRichBlockPhoto,
                InputRichBlockSlideshow,
                InputRichMessage,
                RichMessageButton,
                RichTextBold,
            )
            from pyrogram.enums import ButtonStyle
            from pyrogram.utils import unpack_inline_message_id

            try:
                if self._is_gif_url(result[0]):
                    media_block = InputRichBlockAnimation(
                        animation=InputMediaAnimation(result[0])
                    )
                else:
                    # Slideshow: 3 foto dalam satu blok geser
                    multi = await self.get_image_urls(tag, moe_tag, self._SLIDESHOW_MAX)
                    urls = [result[0]] + [r[0] for r in multi if r[0] != result[0]]
                    urls = urls[:self._SLIDESHOW_MAX]
                    if len(urls) > 1:
                        media_block = InputRichBlockSlideshow(
                            blocks=[
                                InputRichBlockPhoto(photo=InputMediaPhoto(u))
                                for u in urls
                            ]
                        )
                    else:
                        media_block = InputRichBlockPhoto(
                            photo=InputMediaPhoto(result[0])
                        )
                rich = InputRichMessage(
                    blocks=[
                        media_block,
                        InputRichBlockParagraph(
                            text=self.build_caption_rich(
                                self.fmtsec(now), *result[1:]
                            )
                        ),
                        InputRichBlockButtons(
                            [
                                RichMessageButton(
                                    text=RichTextBold(" Refresh"),
                                    style=ButtonStyle.SUCCESS,
                                    callback_data=(
                                        f"animepic/next/"
                                        f"{self.build_callback_payload(tag, moe_tag)}"
                                    ).encode(),
                                ),
                                RichMessageButton(
                                    text=RichTextBold(" Tutup"),
                                    style=ButtonStyle.DANGER,
                                    callback_data=b"0",
                                ),
                            ]
                        ),
                    ]
                )
                rich_raw = await rich.write(client=bot, chat_id=bot.me.id)
                await bot.invoke(
                    rawfn.messages.EditInlineBotMessage(
                        id=unpack_inline_message_id(event.inline_message_id),
                        rich_message=rich_raw,
                    )
                )
                return
            except Exception as rich_err:
                self.logger.warning(f"animepic rich edit failed: {rich_err!r}")

            # Fallback lama: edit media biasa + tombol tempelan
            if self._is_gif_url(result[0]):
                media = InputMediaAnimation(media=result[0], caption=caption)
            else:
                media = InputMediaPhoto(media=result[0], caption=caption)

            await event.edit_message_media(
                media=media, reply_markup=self.build_keyboard(tag, moe_tag),
            )
        except Exception as e:
            await event.answer(f"Error: {html.escape(str(e))}", show_alert=True)

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _safe_respond(self, event: Message, text: str) -> None:
        try:
            await self.respond(event, text)
        except Exception:
            with contextlib.suppress(Exception):
                await event._client.send_message(event.chat.id, text)

    @staticmethod
    @staticmethod
    def parse_query(query: str) -> tuple[str, str | None]:
        normalized = (query or "").strip()
        if not normalized:
            return "", None
        m = re.match(r"^moe\s+(.+)$", normalized, flags=re.IGNORECASE)
        if m:
            wanted = m.group(1).strip()
            return "moe", wanted or None
        return normalized.lower(), None

    @staticmethod
    def parse_callback_payload(payload: str) -> tuple[str, str | None]:
        if payload.startswith("moe::"):
            wanted = unquote(payload[5:]).strip()
            return "moe", wanted or None
        return payload.lower(), None

    @staticmethod
    def build_callback_payload(tag: str, moe_tag: str | None) -> str:
        if tag == "moe" and moe_tag:
            compact = " ".join(moe_tag.strip().split())[:24]
            return f"moe::{quote(compact, safe='')[:40]}"
        return tag

    # ── Image routing ─────────────────────────────────────────────────────────

    async def get_image_urls(self, tag: str, moe_tag: str | None = None, n: int = 10) -> list[tuple]:
        results = []
        for _ in range(n * 3):
            if len(results) >= n:
                break
            r = await self.get_image_url(tag, moe_tag)
            if r and r[0] and not self._is_gif_url(r[0]) and r[0] not in [x[0] for x in results]:
                results.append(r)
        return results

    async def get_image_url(self, tag: str, moe_tag: str | None = None) -> tuple | None:
        for list_attr, func_name, use_moe in self._API_REGISTRY:
            if tag in getattr(self, list_attr):
                try:
                    fn = getattr(self, func_name)
                    result = await fn(moe_tag if use_moe else tag)
                    if result:
                        return result
                except Exception:
                    continue
        return None

    # ── URL utilities ─────────────────────────────────────────────────────────

    @staticmethod
    def _is_valid_url(url: str | None) -> bool:
        return bool(isinstance(url, str) and url.startswith(("http://", "https://")))

    @staticmethod
    def _is_gif_url(url: str | None) -> bool:
        if not isinstance(url, str):
            return False
        return url.split("?", 1)[0].split("#", 1)[0].lower().endswith(".gif")

    @staticmethod
    def _is_valid_non_gif(url: str | None) -> bool:
        return AnimePic._is_valid_url(url) and not AnimePic._is_gif_url(url)

    @staticmethod



    async def _get_from_yandere(self, tag: str) -> tuple | None:
        tag_filter = None if tag in {"yande", "yandere"} else tag
        base_query = "rating:safe order:random"
        query = f"{base_query} {tag_filter}" if tag_filter else base_query

        resp = await self.client.http.get(
            "https://yande.re/post.json", params={"limit": 1, "tags": query}, timeout=10
        )
        if resp.status_code != 200:
            return None

        posts = resp.json() or []
        if tag_filter and (not isinstance(posts, list) or not posts):
            resp = await self.client.http.get(
                "https://yande.re/post.json",
                params={"limit": 1, "tags": base_query},
                timeout=10,
            )
            if resp.status_code != 200:
                return None
            posts = resp.json() or []

        if not isinstance(posts, list) or not posts:
            return None

        post = posts[0]
        url = post.get("sample_url") or post.get("jpeg_url") or post.get("file_url")
        if not self._is_valid_non_gif(url):
            return None

        post_id = post.get("id")
        source = post.get("source") or (f"https://yande.re/post/show/{post_id}" if post_id else None)
        artist = post.get("author")
        return url, artist, {}, source

    async def _get_from_yandere_nsfw(self, tag: str) -> tuple | None:
        base_query = "rating:e order:random"
        if tag == "nsfw":
            query = base_query
        else:
            query = f"{base_query} {tag}"

        resp = await self.client.http.get(
            "https://yande.re/post.json", params={"limit": 1, "tags": query}, timeout=10
        )
        if resp.status_code != 200:
            return None

        posts = resp.json() or []
        if tag_filter and (not isinstance(posts, list) or not posts):
            resp = await self.client.http.get(
                "https://yande.re/post.json",
                params={"limit": 1, "tags": base_query},
                timeout=10,
            )
            if resp.status_code != 200:
                return None
            posts = resp.json() or []

        if not isinstance(posts, list) or not posts:
            return None

        post = posts[0]
        url = post.get("sample_url") or post.get("jpeg_url") or post.get("file_url")
        if not self._is_valid_non_gif(url):
            return None

        post_id = post.get("id")
        source = post.get("source") or (f"https://yande.re/post/show/{post_id}" if post_id else None)
        artist = post.get("author")
        return url, artist, {}, source

    async def _get_from_nekos_nsfw(self, tag: str) -> tuple | None:
        """Fallback NSFW via nekos.life (endpoint /lewd, tanpa key)."""
        resp = await self.client.http.get(
            "https://nekos.life/api/v2/img/lewd", timeout=10
        )
        if resp.status_code != 200:
            return None
        url = (resp.json() or {}).get("url")
        if not self._is_valid_non_gif(url):
            return None
        return url, None, {}, "https://nekos.life"

    async def _get_from_gelbooru_nsfw(self, tag: str) -> tuple | None:
        """Gelbooru NSFW — butuh GELBOORU_USER_ID + GELBOORU_API_KEY di env."""
        uid = os.environ.get("GELBOORU_USER_ID", "").strip()
        key = os.environ.get("GELBOORU_API_KEY", "").strip()
        if not (uid and key):
            return None
        # order:random gak didukung gelbooru -> random offset dari total count
        tag_q = "rating:explicit" if tag == "nsfw" else f"rating:explicit {tag}"
        total = 0
        r1 = await self.client.http.get(
            "https://gelbooru.com/index.php",
            params={
                "page": "dapi", "s": "post", "q": "index", "json": 1,
                "limit": 1, "tags": tag_q,
                "user_id": uid, "api_key": key,
            },
            timeout=10,
        )
        if r1.status_code == 200:
            total = int(((r1.json() or {}).get("@attributes") or {}).get("count") or 0)
            if total == 0:  # tag spesifik kosong -> fallback generic
                tag_q = "rating:explicit"
                r1 = await self.client.http.get(
                    "https://gelbooru.com/index.php",
                    params={
                        "page": "dapi", "s": "post", "q": "index", "json": 1,
                        "limit": 1, "tags": tag_q,
                        "user_id": uid, "api_key": key,
                    },
                    timeout=10,
                )
                total = int(((r1.json() or {}).get("@attributes") or {}).get("count") or 0)
        pid = random.randint(0, max(total - 1, 1)) if total > 1 else 0
        resp = await self.client.http.get(
            "https://gelbooru.com/index.php",
            params={
                "page": "dapi", "s": "post", "q": "index", "json": 1,
                "limit": 1, "pid": pid, "tags": tag_q,
                "user_id": uid, "api_key": key,
            },
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        posts = (resp.json() or {}).get("post") or []
        if isinstance(posts, dict):
            posts = [posts]
        if not posts:
            return None
        post = posts[0]
        url = post.get("sample_url") or post.get("file_url")
        if not self._is_valid_non_gif(url):
            return None
        source = post.get("source") or None
        artist = (post.get("owner") or "").split(" ")[0] or None
        return url, artist, {}, source







    # ── Caption / keyboard builders ───────────────────────────────────────────

    def build_keyboard(self, tag: str, moe_tag: str | None = None):
        payload = self.build_callback_payload(tag, moe_tag)
        return self.ikm([[
            ("Refresh", "data", f"animepic/next/{payload}", "G"),
            (" Tutup", "data", b"0", "R"),
        ]])

    def build_caption_rich(
        self,
        rtt: str,
        artist_name: str | None,
        artist_links: dict | None,
        source_url: str | None,
    ):
        """Caption sebagai RichText (link & bold asli, bukan HTML mentah)."""
        from pyrogram.types.messages_and_media.rich_text import (
            RichTextBold,
            RichTextUrl,
        )

        parts: list = []
        if artist_name:
            parts.append("Artist: ")
            parts.append(artist_name)
            if artist_links:
                links = [
                    RichTextUrl(n, u)
                    for n, u in artist_links.items() if u
                ]
                if links:
                    parts.append(" (")
                    for i, l in enumerate(links):
                        if i:
                            parts.append(" | ")
                        parts.append(l)
                    parts.append(")")
        if source_url:
            if parts:
                parts.append(" | ")
            parts.append(RichTextUrl("Source", source_url))
        parts.append("\n")
        parts.append(RichTextBold(rtt))
        return parts

    def build_caption(
        self,
        rtt: str,
        artist_name: str | None,
        artist_links: dict | None,
        source_url: str | None,
    ) -> str:
        parts = []
        if artist_name:
            artist = f"Artist: {html.escape(artist_name)}"
            if artist_links:
                link_strs = [
                    f'<a href="{u}">{html.escape(n)}</a>'
                    for n, u in artist_links.items() if u
                ]
                if link_strs:
                    artist = f"{artist} ({' | '.join(link_strs)})"
            parts.append(artist)
        if source_url:
            parts.append(f'<a href="{source_url}">Source</a>')

        info = " | ".join(parts)
        body = f"<b><blockquote>{rtt}</blockquote></b>"
        return f"{info}\n{body}" if info else body
