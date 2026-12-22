# bannwafe25/selfbot

Telegram selfbot — modular, MongoDB-backed, kartu rich native kurigram.

## Stack

- Python 3.12–3.14, [Kurigram](https://github.com/KurimuzonAkuma/pyrogram) (Pyrogram fork)
- Rich message **native kurigram** (`Client.send_rich_message`) — tanpa library tambahan
- `uv` untuk dependency management
- MongoDB (Atlas / lokal)
- systemd service `tg-selfbot`

## Deploy VPS baru

```bash
bash deploy.sh
```

Script otomatis: clone/update repo ke `~/apps/selfbot`, `uv sync`, install ffmpeg+node+deno, `npm install` di scrapr, pasang systemd service, start.

Yang harus diisi manual: `.env` (script nge-prompt waktu pertama). Lihat `.env.example`.

Panduan lengkap step-by-step: [docs/DEPLOY.txt](docs/DEPLOY.txt)

## Environment

| Var | Wajib | Fungsi |
|---|---|---|
| `MONGODB_URI` | ya | MongoDB connection string |
| `BOT_TOKEN` | ya | Token bot dari @BotFather |
| `XKIRO_API_KEY` | genai | AI OpenAI-compatible (default) |
| `AI_MODEL` | genai | model AI, mis. `qwen/qwen3.8-max:free` |
| `GEMINI_API_KEY` | genai | aistudio.google.com (alternatif) |
| `IMGBB_API_KEY` | scrapr | upload host gambar |
| `IMGUR_CLIENT_ID` | scrapr | upload host gambar |
| `FERDEV_API_KEY` | scrapr | api.fdevs.com |
| `YTM_API_KEY` | music | key API ytmusic (zpkece.cloud) |
| `YTM_URL` | music | base URL engine ytmusic (default `http://127.0.0.1:8100`) |
| `LOG_GROUP` | opsional | grup log untuk foto profil (`info`) |

`DATABASE_URL` masih diterima sebagai fallback, tapi harus berisi MongoDB URI.

## Perintah

**Tanpa prefix titik.** Ketik polos: `ping`, `help`, `play <judul>`.

Regex tiap modul di-anchor (`^...$`), jadi `.ping` tidak match — `ping` saja.

## Module

| Kategori | Module |
|---|---|
| Admin | Admin Tools, PM Block, Purge, Delete, TTL Guard (view-once → grup log) |
| Chat | Broadcast, Notes, Quotly |
| Unduhan | Scrapr (`dl`), Restricted Saver (`sdl`), YT MP3, Upload |
| Kreatif | Sticker, Brat, Screenshot |
| Anime | AniQuotes, AnimePic |
| Info | Alive, Ping, Sysinfo, Speedtest, SangMata, QRIS |
| Lainnya | GenAI, Music (`play`/`vplay`), TTS, Terminal, Web Screenshot, Debug |

Menu lengkap via `help` di Telegram.

## Rich message

Rich message hanya dirender Telegram untuk akun **bot**. `selfbot/rp.py` adalah
builder blok tipis di atas `pyrogram.types` (tanpa dependency luar):

```python
from selfbot import rp

card = rp.message(
    rp.heading([rp.bold("PING")], size=1),
    rp.divider(),
    rp.para("latency ", rp.italic("7ms")),
    rp.buttons(rp.btn("OK", "ok", style=rp.Style.SUCCESS)),
)
await rp.send(self.client.bot, chat_id, card, fallback_text="PING — 7ms")
```

`rp.send`/`rp.edit`/`rp.reply` otomatis turun ke teks biasa kalau client-nya
bukan bot, dan otomatis meng-int-kan `chat_id` string angka.

## Struktur

```
selfbot/
  modules/    # 1 file = 1 module, auto-discovered
  core/       # client, database, telegram
  methods/    # helper methods injected ke module
  rp.py       # builder rich message (kurigram native)
scrapr/       # bridge Node.js buat dl
deploy.sh     # one-command deploy
run.sh        # manual run (load .env + uv run)
```

## Develop

- Edit module di `selfbot/modules/`, deploy: `cp <file> ~/apps/selfbot/selfbot/modules/` lalu `sudo systemctl restart tg-selfbot`
- Syntax check: `cd ~/selfbot && set -a && source ~/apps/selfbot/.env && set +a && uv run python -c 'import selfbot.modules.<name>'`
- yt-dlp (terpasang 2026.12.12) — jangan diturunin di bawah `>=2026.8.19` (SABR 403 / bot-check)
