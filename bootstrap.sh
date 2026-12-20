#!/usr/bin/env bash
# ============================================================
# ZP Bootstrap — deploy selfbot + ytmusic API di server baru
# Jalankan sebagai root: bash bootstrap.sh
# Catatan: TgMusicBot (bot musik group) deploy manual — lihat bagian bawah file.
# ============================================================
set -euo pipefail

REPO_SELFBOT="https://github.com/bannwafe25/selfbot.git"
REPO_YTM="https://github.com/bannwafe25/ytmusic.git"
BRANCH="staging"

echo "== 1/5 Dependencies =="
apt update -y
apt install -y git python3 python3-venv curl ffmpeg docker.io
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
# Go terbaru
if ! command -v go >/dev/null; then
  curl -sL https://go.dev/dl/go1.23.4.linux-amd64.tar.gz | tar -C /usr/local -xz
  ln -sf /usr/local/go/bin/go /usr/local/bin/go
fi

echo "== 2/5 ytmusic engine (API musik) =="
git clone -b main "$REPO_YTM" /root/apps/ytmusic 2>/dev/null || cd /root/apps/ytmusic
cd /root/apps/ytmusic && go build -o ytmusic2 .
cat > /etc/systemd/system/ytmusic.service <<EOF
[Unit]
Description=YouTube Music InnerTube API (ytmusic)
After=network-online.target

[Service]
ExecStart=/root/apps/ytmusic/ytmusic2
Environment=YTM_API_KEY=zpkeceapi
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload && systemctl enable --now ytmusic

echo "== 3/5 Selfbot =="
cd /root/apps
git clone -b "$BRANCH" "https://github.com/bannwafe25/selfbot.git" 2>/dev/null || true
cd selfbot
test -f .env || { echo "SALIN .env.example -> .env lalu isi: BOT_TOKEN, API_ID/HASH, MONGO_URI(Atlas), YTM_API_KEY, YTM_URL"; exit 1; }
uv sync
cat > /etc/systemd/system/tg-selfbot.service <<EOF
[Unit]
Description=Zulpi Selfbot
After=network-online.target

[Service]
WorkingDirectory=/root/apps/selfbot
EnvironmentFile=/root/apps/selfbot/.env
ExecStart=/root/apps/selfbot/.venv/bin/python -m selfbot
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload && systemctl enable --now tg-selfbot

echo "== 4/5 Cloudflare Tunnel (opsional, expose API ke zpkece.cloud) =="
# butuh: cloudflared tunnel login (interaktif via browser) — skip kalau udah punya
if ! command -v cloudflared >/dev/null; then
  curl -sL -o /usr/local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
  chmod +x /usr/local/bin/cloudflared
fi
# cloudflared tunnel login          # <-- jalankan manual sekali
# cloudflared tunnel create zpmusic
# cloudflared tunnel route dns zpmusic www.zpkece.cloud
# config.yml: hostname www.zpkece.cloud -> http://127.0.0.1:8100
# systemctl enable --now cloudflared-zpmusic

echo "== 5/5 Selesai. Cek: systemctl status ytmusic tg-selfbot =="
