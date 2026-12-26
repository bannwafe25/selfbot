#!/usr/bin/env bash
# ============================================================
# ZP Bootstrap — deploy selfbot di server baru
# Jalankan sebagai root: bash bootstrap.sh
# Catatan: TgMusicBot (bot musik group) deploy manual — lihat bagian bawah file.
# ============================================================
set -euo pipefail

REPO_SELFBOT="https://github.com/bannwafe25/selfbot.git"
BRANCH="staging"

echo "== 1/4 Dependencies =="
apt update -y
apt install -y git python3 python3-venv curl ffmpeg docker.io
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
# Go terbaru
if ! command -v go >/dev/null; then
  curl -sL https://go.dev/dl/go1.23.4.linux-amd64.tar.gz | tar -C /usr/local -xz
  ln -sf /usr/local/go/bin/go /usr/local/bin/go
fi

echo "== 2/4 Selfbot =="
cd /root/apps
git clone -b "$BRANCH" "https://github.com/bannwafe25/selfbot.git" 2>/dev/null || true
cd selfbot
test -f .env || { echo "SALIN .env.example -> .env lalu isi: BOT_TOKEN, MONGODB_URI"; exit 1; }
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

echo "== 3/4 Cloudflare Tunnel (opsional, expose API ke zpkece.cloud) =="
# butuh: cloudflared tunnel login (interaktif via browser) — skip kalau udah punya
if ! command -v cloudflared >/dev/null; then
  curl -sL -o /usr/local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
  chmod +x /usr/local/bin/cloudflared
fi
# cloudflared tunnel login          # <-- jalankan manual sekali
# cloudflared tunnel create zpmusic
# cloudflared tunnel route dns zpmusic www.zpkece.cloud
# systemctl enable --now cloudflared-zpmusic

echo "== 4/4 Selesai. Cek: systemctl status tg-selfbot =="
