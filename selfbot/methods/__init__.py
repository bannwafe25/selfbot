from .debug import Debug
from .format import Format
from .rich import Rich
from .settings import Settings
from .telegram import Telegram

__all__ = ["Methods"]


class Methods(Debug, Format, Rich, Settings, Telegram): ...
