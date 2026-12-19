#!/usr/bin/env bash
# Setup TDLib untuk selfbot sidecar (libtdjson)
# Jalankan sekali di server baru: bash setup_tdlib.sh
set -e
mkdir -p vendor
if [ -f vendor/libtdjson.so ]; then
  echo "vendor/libtdjson.so sudah ada ✅"; exit 0
fi
# Coba pinjem dari TgMusicBot kalau ada
for f in /root/apps/TgMusicBot/libtdjson.so*; do
  if [ -f "$f" ]; then cp "$f" vendor/libtdjson.so && echo "copied dari TgMusicBot ✅"; exit 0; fi
done
# Download prebuilt resmi TDLib
VER="${TDLIB_VERSION:-1.8.29}"
URL="https://github.com/tdlib/td/releases/download/${VER}/tdlib-${VER}-linux.tar.gz"
echo "Downloading $URL ..."
curl -L "$URL" -o /tmp/tdlib.tar.gz
mkdir -p /tmp/tdlibx && tar -xzf /tmp/tdlib.tar.gz -C /tmp/tdlibx
SO=$(find /tmp/tdlibx -name 'libtdjson.so*' | head -1)
if [ -z "$SO" ]; then echo "libtdjson gak ketemu di release ❌"; exit 1; fi
cp "$SO" vendor/libtdjson.so
rm -rf /tmp/tdlib.tar.gz /tmp/tdlibx
echo "vendor/libtdjson.so siap ✅"
