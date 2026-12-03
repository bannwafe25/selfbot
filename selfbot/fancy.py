"""Konversi teks ke gaya Unicode buat judul kartu rich."""

_SANS_BOLD_UPPER = 0x1D5D4  # 𝗔
_SANS_BOLD_LOWER = 0x1D5EE  # 𝗮
_SANS_BOLD_DIGIT = 0x1D7EC  # 𝟬


def sans_bold(text: str) -> str:
    """'Call Joined' -> '𝗖𝗮𝗹𝗹 𝗝𝗼𝗶𝗻𝗲𝗱'"""
    out = []
    for ch in text:
        if "A" <= ch <= "Z":
            out.append(chr(_SANS_BOLD_UPPER + ord(ch) - ord("A")))
        elif "a" <= ch <= "z":
            out.append(chr(_SANS_BOLD_LOWER + ord(ch) - ord("a")))
        elif "0" <= ch <= "9":
            out.append(chr(_SANS_BOLD_DIGIT + ord(ch) - ord("0")))
        else:
            out.append(ch)
    return "".join(out)
