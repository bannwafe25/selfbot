# Centralized API URL registry.
# Modules should import URLs from here instead of hardcoding them.
# This makes it easy to update endpoints in one place.

# ── Deline APIs ──────────────────────────────────────────────────────
# DOMAIN MATI (DNS hilang) — brat pindah ke Ferdev
FERDEV_BASE = "https://api.ferdev.me"
DELINE_BASE = "https://api.deline.web.id"

# ── Brat API ─────────────────────────────────────────────────────────
# Sumber: siputzx (hidup lagi 21 Des 2026, tanpa API key). /image = PNG
# 700x700, /gif = GIF 700x700 beranimasi; param `background` ganti warna
# (dipakai buat mode `-c` ala cewek/pink). /mp4 masih bug — selalu balik
# WebP statis, jadi mode video pakai /gif.
SIPUTZX_BASE = "https://brat.siputzx.my.id"
SIPUTZX_BRAT = f"{SIPUTZX_BASE}/image"
SIPUTZX_BRATVID = f"{SIPUTZX_BASE}/gif"
SIPUTZX_BRAT_CEWEK = "#ff69b4"
DELINE_SCREENSHOT = f"{DELINE_BASE}/tools/screenshot"

# ── Ferdev APIs ──────────────────────────────────────────────────────
FERDEV_ANIMEQUOTE = "https://api.ferdev.me/random/animequote"
FERDEV_APIKEY = "fdv_fnDur2gG2m4dq2uBPzf-nw"

# ── Misc ─────────────────────────────────────────────────────────────
SANGMATA_USERNAME = "@SangMata_BOT"
