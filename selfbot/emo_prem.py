"""ID custom emoji premium milik user (dipakai dgn selfbot.richsend.emo_prem).

Key dipakai di kartu rich: emo_prem("emo_robot", "🤖").
Set: zp_help_emo_by_zpselfbot — pack custom emoji yang DIBUAT oleh bot
@zpselfbot sendiri (stickers.createStickerSet via client bot, sumber visual
= pack NewsEmoji). WAJIB pack owned bot: Telegram menolak/memotong emoji
dari pack milik orang lain saat EDIT inline message — hanya emoji dari
set yang dimiliki bot pengirim yang lolos validasi edit.
"""

CUSTOM_EMOJI_IDS = {
    "emo_ping": 6102610509947742524,    # ⚡️
    "emo_msg": 6104813566177583976,     # 💬
    "emo_proses": 6102424524978924997,  # ✏️
    "emo_sukses": 6104839456240443724,  # ✔️
    "emo_gagal": 6105069808221431225,   # ❌
    "emo_profil": 6104632602025535599,  # 🥸
    "emo_owner": 6104791352606739116,   # 💎
    "emo_warn": 6104906638118888439,    # ⚠️
    "emo_block": 6104667863707034517,   # ⛔️
    "emo_uptime": 6102547043216008782,  # ⌛
    "emo_robot": 6104767618617451310,   # 🤡
    "emo_klip": 6102661748907585825,    # 🎵
    "emo_net": 6104854918122709861,     # 🌐
    "emo_up": 6104670784284795870,      # 🔼
    "emo_down": 6105021717472617902,    # 🔽
    "emo_speed": 6104982916738065349,   # 📊
}
