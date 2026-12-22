"""Helper emoji.

Custom emoji premium (dan tag ``<emoji id=...>``) sudah dibuang — semua
pemanggil cukup pakai emoji teks biasa. Fungsi ``ce()`` dipertahankan supaya
modul tidak perlu diubah satu per satu.
"""


def ce(key: str, fallback: str):
    """Emoji biasa. Custom emoji premium sudah dibuang."""
    return fallback
