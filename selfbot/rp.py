"""Builder blok rich message (kurigram native) — slim, tanpa dependency luar.

Semua fungsi di sini cuma konstruktor tipis di atas ``pyrogram.types``;
tidak ada tipe/kelas sendiri. Dipakai sebagai ``from selfbot import rp``.

Catatan penting soal Telegram:
  - Rich message hanya dirender untuk akun BOT. ``send()``/``edit()``/``reply()``
    otomatis turun ke teks biasa kalau client-nya akun user.
  - ``chat_id`` berupa string angka (mis. ``str(chat.id)``) bisa disalahartikan
    kurigram sebagai nomor telepon, jadi selalu di-int-kan dulu.
"""

from typing import Any

from pyrogram import enums, types

__all__ = [
    "Style", "btn", "url_btn", "buttons",
    "para", "heading", "divider", "footer", "preformatted", "details",
    "expandable_quote", "pull_quote", "table_cell", "table", "map_block", "math_block",
    "photo_block", "video_block", "animation_block", "audio_block", "document_block", "voice_block",
    "photo_media", "video_media", "animation_media", "audio_media", "document_media", "voice_media",
    "caption", "message", "blocks_message", "text",
    "flatten_message", "is_bot_client", "send", "edit", "reply", "quick",
]

# ── teks ────────────────────────────────────────────────────────────
bold = lambda t: types.RichTextBold(text=t)                                    # noqa: E731
italic = lambda t: types.RichTextItalic(text=t)                                # noqa: E731
underline = lambda t: types.RichTextUnderline(text=t)                          # noqa: E731
strike = lambda t: types.RichTextStrikethrough(text=t)                         # noqa: E731
spoiler = lambda t: types.RichTextSpoiler(text=t)                              # noqa: E731
code = lambda t: types.RichTextCode(text=t)                                    # noqa: E731
marked = lambda t: types.RichTextMarked(text=t)                                # noqa: E731
mention = lambda t, u: types.RichTextMention(text=t, username=u)               # noqa: E731
custom_emoji = lambda i, alt: types.RichTextCustomEmoji(                        # noqa: E731
    custom_emoji_id=i, alternative_text=alt
)

# ── tombol ──────────────────────────────────────────────────────────
Style = enums.ButtonStyle
btn = lambda text, cb, style=Style.DEFAULT: types.RichMessageButton(           # noqa: E731
    text=text, callback_data=cb, style=style
)
url_btn = lambda text, url, style=Style.LINK: types.RichMessageButton(         # noqa: E731
    text=text, url=url, style=style
)


def buttons(*btns: "types.RichMessageButton", align: str | None = None) -> types.InputRichBlockButtons:
    """Satu baris tombol (1-8). Panggil berkali-kali untuk beberapa baris."""
    if not 1 <= len(btns) <= 8:
        raise ValueError("satu baris tombol isinya 1-8")
    return types.InputRichBlockButtons(buttons=list(btns), align=align)


# ── media input ─────────────────────────────────────────────────────
def photo_media(media, *, caption: str = "", has_spoiler: bool | None = None, **kw):
    return types.InputMediaPhoto(media=media, caption=caption, has_spoiler=has_spoiler, **kw)


def video_media(media, *, caption: str = "", thumb=None, width=0, height=0, duration=0,
                supports_streaming=True, has_spoiler: bool | None = None, **kw):
    return types.InputMediaVideo(media=media, caption=caption, thumb=thumb, width=width,
                                 height=height, duration=duration,
                                 supports_streaming=supports_streaming,
                                 has_spoiler=has_spoiler, **kw)


def animation_media(media, *, caption: str = "", thumb=None, width=0, height=0, duration=0,
                    has_spoiler: bool | None = None, **kw):
    return types.InputMediaAnimation(media=media, caption=caption, thumb=thumb, width=width,
                                     height=height, duration=duration,
                                     has_spoiler=has_spoiler, **kw)


def audio_media(media, *, caption: str = "", thumb=None, duration=0, performer="", title="", **kw):
    return types.InputMediaAudio(media=media, caption=caption, thumb=thumb, duration=duration,
                                 performer=performer, title=title, **kw)


def document_media(media, *, caption: str = "", thumb=None, **kw):
    return types.InputMediaDocument(media=media, caption=caption, thumb=thumb, **kw)


def voice_media(media, *, caption: str = "", duration=0, **kw):
    return types.InputMediaVoiceNote(media=media, caption=caption, duration=duration, **kw)


def caption(text, credit=None) -> types.RichBlockCaption:
    return types.RichBlockCaption(text=text, credit=credit)


# ── blok ────────────────────────────────────────────────────────────
def para(*parts) -> types.InputRichBlockParagraph:
    return types.InputRichBlockParagraph(text=parts[0] if len(parts) == 1 else list(parts))


def heading(text, size: int = 2) -> types.InputRichBlockSectionHeading:
    return types.InputRichBlockSectionHeading(text=text, size=size)


def divider() -> types.InputRichBlockDivider:
    return types.InputRichBlockDivider()


def footer(text) -> types.InputRichBlockFooter:
    return types.InputRichBlockFooter(text=text)


def preformatted(text, language: str | None = None) -> types.InputRichBlockPreformatted:
    return types.InputRichBlockPreformatted(text=text, language=language)


def details(summary, *blocks, is_open: bool | None = None) -> types.InputRichBlockDetails:
    return types.InputRichBlockDetails(summary=summary, blocks=list(blocks), is_open=is_open)


def expandable_quote(text, credit=None) -> types.InputRichBlockExpandableBlockQuotation:
    return types.InputRichBlockExpandableBlockQuotation(text=text, credit=credit)


def pull_quote(text, credit=None) -> types.InputRichBlockPullQuotation:
    return types.InputRichBlockPullQuotation(text=text, credit=credit)


def table_cell(text=None, *, is_header=None, colspan=None, rowspan=None,
               align=None, valign=None) -> types.RichBlockTableCell:
    return types.RichBlockTableCell(text=text, is_header=is_header, colspan=colspan,
                                    rowspan=rowspan, align=align, valign=valign)


def table(rows, *, bordered=None, striped=None, compact=None, cap=None) -> types.InputRichBlockTable:
    return types.InputRichBlockTable(cells=rows, is_bordered=bordered, is_striped=striped,
                                     is_compact=compact, caption=cap)


def map_block(latitude: float, longitude: float, *, zoom=None, width=None, height=None,
              cap=None) -> types.InputRichBlockMap:
    return types.InputRichBlockMap(location=types.Location(latitude=latitude, longitude=longitude),
                                   zoom=zoom, width=width, height=height, caption=cap)


def math_block(expression: str) -> types.InputRichBlockMathematicalExpression:
    return types.InputRichBlockMathematicalExpression(expression=expression)


def _media_block(cls, field, media, cap):
    return cls(**{field: media, "caption": cap})


def photo_block(media, cap=None) -> types.InputRichBlockPhoto:
    return _media_block(types.InputRichBlockPhoto, "photo", media, cap)


def video_block(media, cap=None) -> types.InputRichBlockVideo:
    return _media_block(types.InputRichBlockVideo, "video", media, cap)


def animation_block(media, cap=None) -> types.InputRichBlockAnimation:
    return _media_block(types.InputRichBlockAnimation, "animation", media, cap)


def audio_block(media, cap=None) -> types.InputRichBlockAudio:
    return _media_block(types.InputRichBlockAudio, "audio", media, cap)


def document_block(media, cap=None) -> types.InputRichBlockDocument:
    return _media_block(types.InputRichBlockDocument, "document", media, cap)


def voice_block(media, cap=None) -> types.InputRichBlockVoiceNote:
    return _media_block(types.InputRichBlockVoiceNote, "voice_note", media, cap)


# ── pesan ───────────────────────────────────────────────────────────
def message(*blocks, media=None, rtl=None, skip_entity_detection=None) -> types.InputRichMessage:
    return types.InputRichMessage(blocks=list(blocks), media=media, is_rtl=rtl,
                                  skip_entity_detection=skip_entity_detection)


blocks_message = message


def text(content) -> types.InputRichMessage:
    return types.InputRichMessage(blocks=[types.InputRichBlockParagraph(text=content)])


# ── fallback teks biasa (rich hanya render di akun bot) ─────────────
_MARKUP = [
    (types.RichTextBold, "**"), (types.RichTextItalic, "__"),
    (types.RichTextUnderline, "--"), (types.RichTextStrikethrough, "~~"),
    (types.RichTextSpoiler, "||"), (types.RichTextCode, "`"),
]


def _flat_rich(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, (list, tuple)):
        return "".join(_flat_rich(n) for n in node)

    inner = _flat_rich(getattr(node, "text", None))
    for cls, mark in _MARKUP:
        if isinstance(node, cls):
            return f"{mark}{inner}{mark}"
    if isinstance(node, types.RichTextUrl):
        return f"[{inner}]({node.url})"
    if isinstance(node, types.RichTextTextMention):
        return f"[{inner}](tg://user?id={node.user.id})"
    if isinstance(node, types.RichTextMention):
        return f"@{node.username}"
    if isinstance(node, types.RichTextCustomEmoji):
        return node.alternative_text or ""
    if isinstance(node, types.RichTextMathematicalExpression):
        return node.expression
    if isinstance(node, types.RichTextButton):
        return f"[{_flat_rich(getattr(node.button, 'text', ''))}]"
    return inner


def _flat_block(block: Any) -> str:
    if isinstance(block, (types.InputRichBlockParagraph, types.InputRichBlockFooter)):
        return _flat_rich(block.text)
    if isinstance(block, types.InputRichBlockSectionHeading):
        return _flat_rich(block.text).upper()
    if isinstance(block, types.InputRichBlockDivider):
        return "───────────"
    if isinstance(block, types.InputRichBlockPreformatted):
        return f"```{block.language or ''}\n{_flat_rich(block.text)}\n```"
    if isinstance(block, (types.InputRichBlockPullQuotation, types.InputRichBlockExpandableBlockQuotation)):
        return f"> {_flat_rich(block.text)}"
    if isinstance(block, types.InputRichBlockButtons):
        return " | ".join(f"[{_flat_rich(b.text)}]" for b in block.buttons)
    if isinstance(block, types.InputRichBlockTable):
        return "\n".join(" | ".join(_flat_rich(c.text) for c in row) for row in block.cells)
    if isinstance(block, types.InputRichBlockDetails):
        return f"{_flat_rich(block.summary)}\n" + "\n".join(_flat_block(b) for b in block.blocks)
    if isinstance(block, types.InputRichBlockThinking):
        return f"[Thinking] {_flat_rich(block.text)}"
    if hasattr(block, "caption"):
        label = type(block).__name__.replace("InputRichBlock", "")
        return f"[{label}]"
    return ""


def flatten_message(rich_message: "types.InputRichMessage") -> str:
    """Teks biasa dari InputRichMessage, buat fallback akun user & logging."""
    if rich_message.markdown:
        return rich_message.markdown
    if rich_message.html:
        return rich_message.html
    return "\n".join(l for l in (_flat_block(b) for b in (rich_message.blocks or [])) if l)


# ── kirim / edit / balas ────────────────────────────────────────────
def _safe_chat_id(chat_id):
    """String angka -> int, supaya resolve_peer tidak mengira nomor telepon."""
    if isinstance(chat_id, str):
        s = chat_id.strip()
        if (s[1:] if s.startswith("-") else s).isdigit():
            return int(s)
    return chat_id


async def is_bot_client(client) -> bool:
    try:
        if client.me is None:
            await client.get_me()
        return bool(client.me and client.me.is_bot)
    except Exception:
        return False


async def send(client, chat_id, msg: "types.InputRichMessage", *, fallback_text=None,
               is_bot=None, reply_markup=None, disable_notification=None,
               reply_parameters=None, effect_id=None):
    cid = _safe_chat_id(chat_id)
    if is_bot if is_bot is not None else await is_bot_client(client):
        return await client.send_rich_message(
            cid, rich_message=msg, reply_markup=reply_markup,
            disable_notification=disable_notification, reply_parameters=reply_parameters,
            effect_id=effect_id,
        )
    return await client.send_message(
        cid, fallback_text if fallback_text is not None else flatten_message(msg),
        reply_markup=reply_markup, disable_notification=disable_notification,
        reply_parameters=reply_parameters,
    )


async def edit(client, chat_id, message_id: int, msg: "types.InputRichMessage", *,
               fallback_text=None, is_bot=None, reply_markup=None):
    cid = _safe_chat_id(chat_id)
    bot = is_bot if is_bot is not None else await is_bot_client(client)
    if bot:
        return await client.edit_message_text(cid, message_id, rich_message=msg,
                                              reply_markup=reply_markup)
    return await client.edit_message_text(
        cid, message_id, fallback_text if fallback_text is not None else flatten_message(msg),
        reply_markup=reply_markup,
    )


async def reply(message_obj: "types.Message", msg: "types.InputRichMessage", *,
                fallback_text=None, is_bot=None, reply_markup=None,
                disable_notification=None):
    client = message_obj._client
    if is_bot if is_bot is not None else await is_bot_client(client):
        return await message_obj.reply_rich(rich_message=msg, reply_markup=reply_markup,
                                            disable_notification=disable_notification)
    return await message_obj.reply_text(
        fallback_text if fallback_text is not None else flatten_message(msg),
        reply_markup=reply_markup, disable_notification=disable_notification,
    )


async def quick(client, chat_id, plain_text: str, **kw):
    return await send(client, chat_id, text(plain_text), fallback_text=plain_text, **kw)
