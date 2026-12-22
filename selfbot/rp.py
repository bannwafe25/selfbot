"""Builder blok rich message — tipis di atas ``pyrogram.types``, tanpa dependency luar.

Modul ini **hanya** konstruktor. Pengiriman ada di :mod:`selfbot.rich`.
"""

from typing import Any

from pyrogram import enums, types

__all__ = [
    "Style", "btn", "url_btn", "buttons",
    "bold", "italic", "underline", "strike", "spoiler", "code", "marked",
    "mention", "custom_emoji",
    "para", "heading", "divider", "footer", "preformatted", "details",
    "expandable_quote", "pull_quote", "table_cell", "table", "map_block",
    "math_block", "photo_block", "video_block", "animation_block", "audio_block",
    "document_block", "voice_block", "photo_media", "video_media",
    "animation_media", "audio_media", "document_media", "voice_media", "caption",
    "message", "blocks_message", "text", "flatten",
]

Style = enums.ButtonStyle


# ── teks ────────────────────────────────────────────────────────────
def bold(text: Any) -> types.RichTextBold:
    return types.RichTextBold(text=text)


def italic(text: Any) -> types.RichTextItalic:
    return types.RichTextItalic(text=text)


def underline(text: Any) -> types.RichTextUnderline:
    return types.RichTextUnderline(text=text)


def strike(text: Any) -> types.RichTextStrikethrough:
    return types.RichTextStrikethrough(text=text)


def spoiler(text: Any) -> types.RichTextSpoiler:
    return types.RichTextSpoiler(text=text)


def code(text: Any) -> types.RichTextCode:
    return types.RichTextCode(text=text)


def marked(text: Any) -> types.RichTextMarked:
    return types.RichTextMarked(text=text)


def mention(text: Any, username: str) -> types.RichTextMention:
    return types.RichTextMention(text=text, username=username)


def custom_emoji(custom_emoji_id: str, alternative_text: str) -> types.RichTextCustomEmoji:
    return types.RichTextCustomEmoji(
        custom_emoji_id=custom_emoji_id, alternative_text=alternative_text
    )


# ── tombol ──────────────────────────────────────────────────────────
def btn(text, callback_data, style: "enums.ButtonStyle" = Style.DEFAULT) -> types.RichMessageButton:
    return types.RichMessageButton(text=text, callback_data=callback_data, style=style)


def url_btn(text, url: str, style: "enums.ButtonStyle" = Style.LINK) -> types.RichMessageButton:
    return types.RichMessageButton(text=text, url=url, style=style)


def buttons(*btns: types.RichMessageButton, align: str | None = None) -> types.InputRichBlockButtons:
    """Satu baris tombol (1-8). Panggil berkali-kali untuk beberapa baris."""
    if not 1 <= len(btns) <= 8:
        raise ValueError("satu baris tombol isinya 1-8")
    return types.InputRichBlockButtons(buttons=list(btns), align=align)


# ── media input ─────────────────────────────────────────────────────
def photo_media(media, *, caption: str = "", has_spoiler: bool | None = None, **kw):
    return types.InputMediaPhoto(media=media, caption=caption, has_spoiler=has_spoiler, **kw)


def video_media(media, *, caption: str = "", thumb=None, width=0, height=0, duration=0,
                supports_streaming=True, has_spoiler: bool | None = None, **kw):
    return types.InputMediaVideo(
        media=media, caption=caption, thumb=thumb, width=width, height=height,
        duration=duration, supports_streaming=supports_streaming, has_spoiler=has_spoiler, **kw
    )


def animation_media(media, *, caption: str = "", thumb=None, width=0, height=0, duration=0,
                    has_spoiler: bool | None = None, **kw):
    return types.InputMediaAnimation(
        media=media, caption=caption, thumb=thumb, width=width, height=height,
        duration=duration, has_spoiler=has_spoiler, **kw
    )


def audio_media(media, *, caption: str = "", thumb=None, duration=0, performer="", title="", **kw):
    return types.InputMediaAudio(
        media=media, caption=caption, thumb=thumb, duration=duration,
        performer=performer, title=title, **kw
    )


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
    return types.RichBlockTableCell(
        text=text, is_header=is_header, colspan=colspan, rowspan=rowspan,
        align=align, valign=valign
    )


def table(rows, *, bordered=None, striped=None, compact=None, cap=None) -> types.InputRichBlockTable:
    return types.InputRichBlockTable(
        cells=rows, is_bordered=bordered, is_striped=striped,
        is_compact=compact, caption=cap
    )


def map_block(latitude: float, longitude: float, *, zoom=None, width=None, height=None,
              cap=None) -> types.InputRichBlockMap:
    return types.InputRichBlockMap(
        location=types.Location(latitude=latitude, longitude=longitude),
        zoom=zoom, width=width, height=height, caption=cap,
    )


def math_block(expression: str) -> types.InputRichBlockMathematicalExpression:
    return types.InputRichBlockMathematicalExpression(expression=expression)


def photo_block(media, cap=None) -> types.InputRichBlockPhoto:
    return types.InputRichBlockPhoto(photo=media, caption=cap)


def video_block(media, cap=None) -> types.InputRichBlockVideo:
    return types.InputRichBlockVideo(video=media, caption=cap)


def animation_block(media, cap=None) -> types.InputRichBlockAnimation:
    return types.InputRichBlockAnimation(animation=media, caption=cap)


def audio_block(media, cap=None) -> types.InputRichBlockAudio:
    return types.InputRichBlockAudio(audio=media, caption=cap)


def document_block(media, cap=None) -> types.InputRichBlockDocument:
    return types.InputRichBlockDocument(document=media, caption=cap)


def voice_block(media, cap=None) -> types.InputRichBlockVoiceNote:
    return types.InputRichBlockVoiceNote(voice_note=media, caption=cap)


# ── pesan ───────────────────────────────────────────────────────────
def message(*blocks, media=None, rtl=None, skip_entity_detection=None) -> types.InputRichMessage:
    return types.InputRichMessage(
        blocks=list(blocks), media=media, is_rtl=rtl,
        skip_entity_detection=skip_entity_detection
    )


blocks_message = message


def text(content) -> types.InputRichMessage:
    return types.InputRichMessage(blocks=[types.InputRichBlockParagraph(text=content)])


# ── teks biasa (rich hanya dirender di akun bot) ────────────────────
_FORMAT = [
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
    for cls, mark in _FORMAT:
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
    if isinstance(block, (types.InputRichBlockPullQuotation,
                          types.InputRichBlockExpandableBlockQuotation)):
        return f"> {_flat_rich(block.text)}"
    if isinstance(block, types.InputRichBlockButtons):
        return " | ".join(f"[{_flat_rich(b.text)}]" for b in block.buttons)
    if isinstance(block, types.InputRichBlockTable):
        return "\n".join(" | ".join(_flat_rich(c.text) for c in row) for row in block.cells)
    if isinstance(block, types.InputRichBlockDetails):
        return f"{_flat_rich(block.summary)}\n" + "\n".join(_flat_block(b) for b in block.blocks)
    if isinstance(block, types.InputRichBlockThinking):
        return f"[Thinking] {_flat_rich(block.text)}"
    if isinstance(block, types.InputRichBlockMathematicalExpression):
        return block.expression
    if hasattr(block, "caption"):
        return f"[{type(block).__name__.replace('InputRichBlock', '')}]"
    return ""


def flatten(rich_message: types.InputRichMessage) -> str:
    """Teks biasa dari InputRichMessage — fallback akun non-bot & logging."""
    if rich_message.markdown:
        return rich_message.markdown
    if rich_message.html:
        return rich_message.html
    blocks = rich_message.blocks or []
    return "\n".join(line for line in (_flat_block(b) for b in blocks) if line)
