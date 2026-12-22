"""Custom emoji premium + helper ``ce()``.

Custom emoji hanya dirender kalau pesan dikirim lewat inline bot.
Pesan yang diedit akun non-premium tampil fallback emoji standar.
Set: NewsEmoji (t.me/addemoji/NewsEmoji).
"""

CUSTOM_EMOJI_IDS = {
    "emo_ping": 5456140674028019486,    # ⚡️
    "emo_msg": 5443038326535759644,     # 💬
    "emo_now": 5294339927318739359,     # 🎙
    "emo_ok": 5242668090608611197,      # ✅
    "emo_no": 5244570520602566669,      # 🚫
    "emo_pm": 6025976301838405549,      # ⛔ heading PM
    "emo_proses": 5395444784611480792,  # ✏️
    "emo_sukses": 5206607081334906820,  # ✔️
    "emo_gagal": 5210952531676504517,   # ❌
    "emo_tutup": 5445267414562389170,   # 🚫
    "emo_profil": 5391112412445288650,  # 🥸
    "emo_owner": 5427168083074628963,   # 💎
    "emo_warn": 5447644880824181073,    # ⚠️
    "emo_block": 5260293700088511294,   # ⛔️
    "emo_uptime": 5386367538735104399,  # ⌛
    "emo_robot": 5269531045165816230,   # 🤡
    "emo_klip": 5463107823946717464,    # 🎵
    "emo_net": 5447410659077661506,     # 🌐
    "emo_up": 5449683594425410231,      # 🔼
    "emo_down": 5447183459602669338,    # 🔽
    "emo_down2": 5296445736899081979,   # 📥
    "emo_speed": 5231200819986047254,   # 📊
"emo_mode": 5341715473882955310,    # ⚙️
"emo_mute": 5388632425314140043,    # 🔈
"emo_link": 5271604874419647061,    # 🔗
"emo_direct": 5416117059207572332,  # ➡️
"emo_cash": 5409048419211682843,   # 🚫
"emo_back": 5222391476989731666,    # ⬅️
"emo_stop": 5298731131946955173,    # ⛔
}


def ce(key: str, fallback: str):
    """Custom emoji premium dengan fallback emoji biasa."""
    from selfbot import rp

    cid = CUSTOM_EMOJI_IDS.get(key)
    return rp.custom_emoji(str(cid), fallback) if cid else fallback
