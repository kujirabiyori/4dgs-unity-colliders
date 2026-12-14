"""表示の言語 (日本語 / 英語)。環境変数 FDGS_LANG (ja / en) で決まり、なければ OS の言語に合わせる。"""

import os


def _os_lang():
    if os.name == "nt":
        import ctypes
        return "ja" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x11 else "en"
    return "ja" if os.environ.get("LANG", "").startswith("ja") else "en"


def get_lang():
    lang = os.environ.get("FDGS_LANG")
    return lang if lang in ("ja", "en") else _os_lang()


def set_lang(lang):
    """ここから動かす子プロセスにも引き継がれる。"""
    os.environ["FDGS_LANG"] = lang


def tr(ja, en):
    return ja if get_lang() == "ja" else en
