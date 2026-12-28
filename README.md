# bannwafe25/selfbot

Telegram selfbot — modular (36 modul), MongoDB-backed, kartu rich native kurigram, tanpa prefix.

## Stack

- Python 3.12–3.14, [Kurigram](https://github.com/KurimuzonAkuma/pyrogram) 2.2.28 (Pyrogram fork)
- Rich message **native kurigram** — tanpa library tambahan
- `uv` untuk dependency management
- MongoDB (lokal / Atlas) untuk session, notes, settings, cache peer
- systemd service `tg-selfbot`
- ffmpeg/ffprobe (sticker, brat, tts, ytmp3)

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
cp .env.example .env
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

### 6b. `dl` / `scrapr` (TikTok & Instagram)

Modul `dl` butuh **Node.js** (bridge `scrapr/bridge.js`) — tanpa Docker, tanpa login.

- **TikTok** -> `tiktok.snaptik` via node bridge `@coflyn/scrapr` (butuh Node.js + `npm install` di `scrapr/`).
- **Instagram** -> `instagram.snapsave` (bridge yang sama).
- Platform lain (mediafire, sfile, terabox, fb, x, tiktok, dll) juga lewat bridge yang sama.

Cek manual tanpa bot:

```bash
node scrapr/bridge.js tiktok.snaptik "https://www.tiktok.com/@tiktok/video/7106594312292453675" | head -c 300
```

Gak ada env yang perlu diisi buat dua platform ini.

### 6c. `bypass` (shortlink)

Resolver shortlink (`bypass <url>` atau reply pesan berisi link), 3 lapis:

1. **move2link.co** -> API internal siendu (token JWT + dwell 13.5s per step)
2. **native handlers + redirect-follow** (`selfbot/vendor/shortlink/bypass.py`, 1240+ domain dari daftar PeterDaveHello, pakai `curl`)
3. **Camoufox** (`/root/fox/fox`) -> kalau dua-duanya gagal karena Cloudflare. Opsional: kalau `/root/fox` gak ada, lapis ini di-skip aja.

Buat Camoufox (opsional):

```bash
# butuh python venv + camoufox; CLI-nya di /root/fox/fox (atau ~/.local/bin/fox)
/root/fox/fox "https://tinyurl.com/xxxx" 6 --dump   # -> baris 'URL  :' = tujuan
```

Gak ada env wajib.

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
