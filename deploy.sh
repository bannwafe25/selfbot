#!/usr/bin/env bash
# ============================================================
# Deploy otomatis Selfbot (github.com/bannwafe25/selfbot)
# Pakai: bash deploy.sh
# ============================================================
set -e

APP_DIR="$HOME/apps/selfbot"
SERVICE_NAME="tg-selfbot"

echo "==> [1/6] Cek dependencies..."
if ! command -v git &>/dev/null; then
    echo "git tidak ada. Install dulu: sudo apt install -y git"
    exit 1
fi
if ! command -v uv &>/dev/null; then
    echo "==> uv belum ada, installing..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

echo "==> [2/6] Clone / update repo..."
if [ -d "$APP_DIR/.git" ]; then
    cd "$APP_DIR"
    git pull origin staging
else
    mkdir -p "$HOME/apps"
    git clone https://github.com/bannwafe25/selfbot.git "$APP_DIR"
    cd "$APP_DIR"
fi

echo "==> [3/6] Install dependencies..."
uv sync

# deps Node buat Scrapr (.dl)
cd "$APP_DIR/scrapr" 2>/dev/null && npm install --silent >/dev/null 2>&1
cd "$APP_DIR"

echo "==> [4/6] Cek file .env..."
if [ ! -f .env ]; then
    cp .env.example .env
    echo ""
    echo "!!! .env baru dibuat. ISI DULU:"
    echo "    nano $APP_DIR/.env"
    echo "    (MONGODB_URI, BOT_TOKEN, GEMINI_API_KEY)"
    echo "    lalu jalankan lagi: bash deploy.sh"
    exit 1
fi

echo "==> [4b/6] Cek ffmpeg & node (buat .song/.vsong)..."
if ! command -v ffmpeg &>/dev/null; then
    echo "==> ffmpeg belum ada, installing..."
    sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg
fi
if ! command -v node &>/dev/null; then
    echo "==> node belum ada, installing..."
    (curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && sudo apt-get install -y -qq nodejs) \
        || sudo apt-get install -y -qq nodejs npm
fi

echo "==> [4c/6] Cek cookies YouTube..."
COOKIE_PATH="${YTDLP_COOKIES:-$APP_DIR/cookies.txt}"
if [ ! -f "$COOKIE_PATH" ]; then
    # fallback path lama
    if [ -f "$HOME/cookies.txt" ]; then
        cp "$HOME/cookies.txt" "$COOKIE_PATH"
        echo "✅ Cookies dipindah dari $HOME/cookies.txt ke $COOKIE_PATH"
    else
        echo "⚠️  cookies.txt tidak ditemukan di $COOKIE_PATH"
        echo "    Tanpa cookies, .song/.vsong YouTube pasti kena bot-check."
        echo "    Salin cookies dari VPS lama: scp vps-lama:$APP_DIR/cookies.txt $COOKIE_PATH"
    fi
else
    echo "✅ Cookies ditemukan: $COOKIE_PATH"
fi

echo "==> [4d/6] Cek deno + config yt-dlp (challenge solver YouTube)..."
if ! command -v deno &>/dev/null; then
    echo "==> deno belum ada, installing..."
    curl -fsSL https://deno.land/install.sh | DENO_INSTALL="$HOME/.deno" sh >/dev/null 2>&1
    sudo ln -sf "$HOME/.deno/bin/deno" /usr/local/bin/deno
fi
export PATH="$HOME/.deno/bin:$PATH"
if command -v deno &>/dev/null; then
    echo "✅ deno: $(deno --version 2>/dev/null | head -1)"
else
    echo "⚠️  deno gagal terpasang — yt-dlp bisa kena 403 challenge YouTube"
fi
mkdir -p "$HOME/.config/yt-dlp"
if [ ! -f "$HOME/.config/yt-dlp/config" ]; then
    printf -- '--remote-components\nejs:github\n' > "$HOME/.config/yt-dlp/config"
    echo "✅ config yt-dlp dibuat (ejs:github)"
fi

echo "==> [4e/6] Setup TDLib sidecar (kartu rich native)..."
bash "$APP_DIR/setup_tdlib.sh"

echo "==> [5/6] Pasang systemd service..."
sudo tee /etc/systemd/system/$SERVICE_NAME.service >/dev/null <<EOF
[Unit]
Description=TG Selfbot
After=network-online.target

[Service]
WorkingDirectory=$APP_DIR
ExecStart=$HOME/.local/bin/uv run selfbot
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload

echo "==> [6/6] Start service..."
sudo systemctl enable --now $SERVICE_NAME
sleep 8
sudo systemctl restart $SERVICE_NAME
sleep 45

if systemctl is-active --quiet $SERVICE_NAME; then
    echo ""
    echo "✅ DEPLOY BERHASIL! Selfbot aktif."
    echo "   Log live: journalctl -u $SERVICE_NAME -f"
else
    echo ""
    echo "❌ Service belum aktif. Cek log:"
    echo "   journalctl -u $SERVICE_NAME -n 30"
fi
