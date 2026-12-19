# bannwafe25/selfbot

Telegram selfbot — modular, MongoDB-backed, kartu rich inline.

## Stack

- Python 3.12–3.14, [Kurigram](https://github.com/KurimuzonAkuma/pyrogram) (Pyrogram fork)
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
| `GEMINI_API_KEY` | genai | aistudio.google.com |
| `AI_API_KEY` | opsional | AI API alternatif |
| `IMGBB_API_KEY` | scrapr | upload host gambar |
| `IMGUR_CLIENT_ID` | scrapr | upload host gambar |
| `FERDEV_API_KEY` | scrapr | api.fdevs.com |
| `YTM_API_KEY` | music | key API ytmusic (zpkece.cloud) |
| `YTM_URL` | music | base URL engine ytmusic (default `http://127.0.0.1:8100`) |
| `LOG_GROUP` | opsional | grup log untuk foto profil (`info`) |

`DATABASE_URL` masih diterima sebagai fallback, tapi harus berisi MongoDB URI.

## Module

| Kategori | Module |
|---|---|
| Admin | Admin Tools, PM Block, Purge, Delete, TTL Guard (view-once → grup log) |
| Chat | Broadcast, Notes, Quotly |
| Unduhan | Scrapr (`.dl`), Restricted Saver (`.sdl`), YT MP3, Upload |
| Kreatif | Sticker, Brat, Screenshot |
| Anime | AniQuotes, AnimePic |
| Info | Alive, Ping, Sysinfo, Speedtest, SangMata, QRIS |
| Lainnya | GenAI, Music (`.play`), TTS, Terminal, Web Screenshot, Debug |

Menu lengkap via `.help` di Telegram.

## Struktur

```
selfbot/
  modules/    # 1 file = 1 module, auto-discovered
  core/       # client, database, telegram
  methods/    # helper methods injected ke module
scrapr/       # bridge Node.js buat .dl
deploy.sh     # one-command deploy
run.sh        # manual run (load .env + uv run)
```

## Develop

- Edit module di `selfbot/modules/`, deploy: `cp <file> ~/apps/selfbot/selfbot/modules/` lalu `sudo systemctl restart tg-selfbot`
- Syntax check: `cd ~/selfbot && set -a && source ~/apps/selfbot/.env && set +a && uv run python -c 'import selfbot.modules.<name>'`
- yt-dlp di-pin `>=2026.8.19` — jangan diturunin (SABR 403 / bot-check)
