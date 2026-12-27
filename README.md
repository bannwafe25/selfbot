# bannwafe25/selfbot

Telegram selfbot — modular (36 modul), MongoDB-backed, kartu rich native kurigram, tanpa prefix.

## Stack

- Python 3.12–3.14, [Kurigram](https://github.com/KurimuzonAkuma/pyrogram) 2.2.28 (Pyrogram fork)
- Rich message **native kurigram** — tanpa library tambahan
- `uv` untuk dependency management
- MongoDB (lokal / Atlas) untuk session, notes, settings, cache peer
- systemd service `tg-selfbot`
- ffmpeg/ffprobe (sticker, brat, tts, ytmp3)
- Docker + [cobalt](https://github.com/imputnet/cobalt) lokal (modul `scrapr`/`dl`)

## Install di server baru

### 1. System deps

```bash
apt update
apt install -y git ffmpeg curl
```

### 2. Clone repo

```bash
mkdir -p ~/apps && cd ~/apps
git clone https://github.com/bannwafe25/selfbot.git
cd selfbot
```

Kalau repo privat, login pakai GitHub PAT dulu (`gh auth login` atau embed token di URL).

### 3. Install uv

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 4. Install dependencies

```bash
uv sync
```

Otomatis bikin `.venv` + pasang Python 3.14 & semua package sesuai `pyproject.toml`/`uv.lock`, termasuk `yt-dlp` (buat `song`).

### 5. Bikin `.env`

```bash
nano .env
```

Isi minimal:

```env
MONGODB_URI=mongodb://localhost:27017/selfbot   # atau link MongoDB Atlas
BOT_TOKEN=123456:ABC...                          # token bot dari @BotFather
XKIRO_API_KEY=...                                # modul AI (GenAI) — alternatif GEMINI_API_KEY
AI_MODEL=...
```

Opsional: `LOG_GROUP`, `IMGBB_API_KEY`, `IMGUR_CLIENT_ID`, `FERDEV_API_KEY`, `GEMINI_API_KEY` (kalau gak pakai XKIRO).

### 6. Cookies YouTube (buat `song`)

Export cookies YouTube dari browser (ekstensi "Get cookies.txt LOCALLY", format Netscape), simpan sebagai `cookies.txt` di root repo:

```bash
chmod 600 cookies.txt
```

Kalau file ini expired, `song` gagal dengan `Sign in to confirm you're not a bot`. Export ulang kalau error itu muncul.

### 7. Tes jalan manual

```bash
uv run selfbot
```

Kalau muncul `Selfbot Started` -> aman. Session & cache peer bakal tersimpan di MongoDB, jadi restart berikutnya nggak perlu login ulang.

### 8. Biar auto jalan (systemd)

```bash
sudo nano /etc/systemd/system/tg-selfbot.service
```

Isi (sesuaikan path kalau user bukan root):

```ini
[Unit]
Description=TG Selfbot
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/root/apps/selfbot
EnvironmentFile=/root/apps/selfbot/.env
Environment=PATH=/root/apps/selfbot/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin
ExecStart=/root/.local/bin/uv run selfbot
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now tg-selfbot
sudo journalctl -u tg-selfbot -f   # lihat log live
```

### 6b. Cobalt (buat `dl` / `scrapr`)

Modul `dl` download sosmed (TikTok, IG, FB, X, Reddit, dll) lewat API cobalt lokal — bukan node scraper lagi.

```bash
mkdir -p ~/cobalt && cd ~/cobalt
```

Bikin `docker-compose.yml`:

```yaml
services:
  cobalt:
    image: ghcr.io/imputnet/cobalt:11
    init: true
    read_only: true
    restart: unless-stopped
    container_name: cobalt
    ports:
      - 127.0.0.1:9000:9000/tcp
    environment:
      API_URL: "http://127.0.0.1:9000/"
      API_AUTH_REQUIRED: "0"
```

```bash
docker compose up -d
```

Cek: `curl -s http://127.0.0.1:9000/` -> keluar JSON versi cobalt.

Kalau mau ganti alamat cobalt, set env `COBALT_URL` di `.env` (default `http://127.0.0.1:9000/`).

**TikTok & Instagram** otomatis pakai jalur cadangan kalau cobalt kena blok:
- TikTok -> api publik **tikwm.com** (server IP HK diblok TikTok)
- Instagram -> **saveinsta.to** scrape (tanpa login; post publik, carousel, reels)

Jadi dua platform itu jalan walau tanpa cookies. Untuk X/Reddit atau konten IG private, taruh `cookies.json` di `~/cobalt` lalu `docker compose restart` (contoh format: `docs/examples/cookies.example.json` di repo cobalt).

## Update

```bash
cd ~/apps/selfbot
git pull
uv sync
sudo systemctl restart tg-selfbot
```

Atau ketik `restart` di chat selfbot (modul `restart` auto pull + restart).

## Catatan

1. Satu `BOT_TOKEN` cuma bisa dipakai 1 bot — kalau selfbot lama masih jalan di server lain, matiin dulu.
2. Session Telegram tersimpan di MongoDB (`MONGODB_URI`). Selama URI sama, nggak perlu login ulang.
3. Jangan pernah commit `.env`, `cookies.txt`, atau `*.session` ke repo (udah di-gitignore).
4. Detail panduan lama ada di [docs/DEPLOY.txt](docs/DEPLOY.txt).
