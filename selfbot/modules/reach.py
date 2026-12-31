"""Agent Reach — baca & cari internet lewat CLI agent-reach (github, web, youtube, dll).

CLI dipanggil di executor (subprocess blocking), output JSON diparse jadi kartu rich.
Install: uv tool install https://github.com/Panniantong/Agent-Reach/releases/latest/download/agent-reach.zip
"""

import asyncio
import contextlib
import html
import json
import os
import re
import shutil

from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler
from selfbot.module import Module

PATTERN = re.compile(r"^reach(?:\s+([\s\S]+))?$", re.IGNORECASE)

BIN_CANDIDATES = ("/root/.local/bin/agent-reach",)
DEFAULT_TIMEOUT = 90


def _find_bin() -> str | None:
    p = shutil.which("agent-reach")
    if p:
        return p
    for c in BIN_CANDIDATES:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def _run_cli(args: list[str], timeout: int = DEFAULT_TIMEOUT) -> tuple[dict | None, str]:
    """Sinkron: jalanin agent-reach <args> → (json, err). Panggil dari executor."""
    import subprocess

    binp = _find_bin()
    if not binp:
        return None, "agent-reach gak ketemu (install dulu: uv tool install ...agent-reach.zip)"
    try:
        r = subprocess.run(
            [binp, *args],
            capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "PATH": os.environ.get("PATH", "") + ":/root/.local/bin"},
        )
    except subprocess.TimeoutExpired:
        return None, f"timeout {timeout}s"
    except Exception as e:
        return None, str(e)

    out = (r.stdout or "").strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except Exception:
            continue
        return data, ""
    err = (r.stderr or "").strip() or out or f"exit {r.returncode}"
    return None, err[:300]


def _clip(s: object, n: int) -> str:
    t = str(s or "").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def _fmt_item_lines(items: list[dict], limit: int = 8) -> list[str]:
    lines: list[str] = []
    for i, it in enumerate(items[:limit], 1):
        title = _clip(it.get("title") or it.get("name") or "-", 90)
        url = str(it.get("url") or "").strip()
        text = _clip(it.get("text") or it.get("description") or "", 160).replace("\n", " ")
        author = str(it.get("author") or "").strip()
        head = f"{i}. {title}"
        if author:
            head += f" — @{author.lstrip('@')}"
        lines.append(head)
        if text:
            lines.append(f"   {text}")
        if url:
            lines.append(f"   {url}")
    return lines


class Reach(Module):
    name = "Agent Reach"
    cmds = "reach <channel> <action> {args} · reach read {url} · reach channels"
    desc = {
        "channel": "github, web, youtube, bilibili, v2ex, twitter, reddit, dll",
        "action": "search / read / profile / hot / subtitle ... (lihat reach channels)",
        "e.g.": "reach github search gramjs · reach web read https://example.com · reach youtube search lofi",
    }

    async def _send(self, event: Message, heading: str, blocks_extra: list | None = None,
                    raw_lines: list[str] | None = None) -> None:
        from selfbot import rp

        blocks = [rp.heading([rp.marked(rp.bold(heading))], size=2)]
        if blocks_extra:
            blocks.extend(blocks_extra)
        else:
            blocks.append(rp.preformatted("\n".join(raw_lines or []) or "-", language="text"))
        blocks.append(rp.buttons(
            rp.btn("Tutup", callback_data=b"0", style=rp.Style.DANGER),
            align="center",
        ))
        if await self.rich_send(event, blocks, prefix="reach"):
            return
        fallback = heading + "\n" + "\n".join(raw_lines or [])
        with contextlib.suppress(Exception):
            await event.edit_text(f"<b>{html.escape(heading)}</b>\n<pre>{html.escape(_clip(fallback, 3800))}</pre>")

    @handler(filters.regex(PATTERN), 1)
    async def on_message_out(self, event: Message) -> None:
        if not isinstance(event, Message):
            return
        m = PATTERN.match((event.text or "").strip())
        if not m:
            return
        arg = (m.group(1) or "").strip()
        if not arg or arg.lower() in ("help", "?"):
            await self._send(
                event, "Agent Reach",
                raw_lines=[
                    "reach <channel> <action> [args]",
                    "reach read <url>",
                    "reach channels",
                    "",
                    "channel: github · web · youtube · bilibili · v2ex",
                    "         twitter · reddit · instagram · facebook · dll",
                    "",
                    "contoh:",
                    "  reach github search gramjs",
                    "  reach github read Panniantong/Agent-Reach",
                    "  reach web read https://example.com",
                    "  reach youtube search lofi hip hop",
                    "  reach read https://github.com/Panniantong/Agent-Reach",
                    "",
                    "channel login (twitter/reddit/dll) butuh sesi browser:",
                    "  agent-reach login <channel>  (di terminal)",
                ],
            )
            return

        parts = arg.split()
        loop = asyncio.get_running_loop()
        data, err = await loop.run_in_executor(None, _run_cli, parts)

        if err and not data:
            await self._send(event, "Agent Reach — error", raw_lines=[err])
            return
        if not data or not data.get("ok"):
            msg = ""
            if data and data.get("error"):
                e = data["error"]
                msg = f"{e.get('code') or 'ERROR'}: {e.get('message') or ''}"
            await self._send(
                event, "Agent Reach — gagal",
                raw_lines=[msg or "tidak ada output", "", "args: reach " + arg],
            )
            return

        items = data.get("items") or []
        ch = data.get("channel") or "-"
        act = data.get("action") or "-"
        heading = f"Reach — {ch} {act}"

        if not items:
            await self._send(event, heading, raw_lines=["(kosong)"])
            return

        lines = _fmt_item_lines(items)
        # buat read: body item pertama panjang -> pakai preformatted biar rapi
        if act in ("read", "subtitle", "profile", "thread", "jobs", "node", "user", "hot", "subreddit", "comments", "tweet", "tweets"):
            first = items[0]
            title = _clip(first.get("title") or "", 90)
            url = str(first.get("url") or "")
            body = _clip(first.get("text") or "", 3000)
            lines = []
            if title:
                lines.append(title)
            if url:
                lines.append(url)
            if body:
                lines += ["", body]
            if len(items) > 1:
                lines += ["", f"(+{len(items) - 1} item lain)"]

        await self._send(event, heading, raw_lines=lines)
