# log_config.py
import logging
import logging.handlers
import sys

def _mask_token(text: str, token: str) -> str:
    """Заменяет токен в тексте на звёздочки, чтобы он не попал в файл."""
    if token and token in text:
        return text.replace(token, "***TOKEN***")
    return text

class TokenMaskingFormatter(logging.Formatter):
    """
    Обычный текстовый форматтер, но вычищает токен из сообщения.
    """
    def __init__(self, fmt=None, datefmt=None, token: str = ""):
        super().__init__(fmt, datefmt)
        self.token = token

    def format(self, record):
        original = super().format(record)
        return _mask_token(original, self.token)


def setup_logging(level: int = logging.INFO, token: str = "", log_file: str = "sync.log") -> None:
    root = logging.getLogger()
    root.setLevel(level)
    if root.handlers:
        root.handlers.clear()

    text_fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    date_fmt = "%Y-%m-%d %H:%M:%S"

    # --- Консоль: только INFO и выше, без urllib3 ---
    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(level)
    sh.setFormatter(TokenMaskingFormatter(text_fmt, date_fmt, token=token))
    root.addHandler(sh)

    # --- Файл: всё, включая DEBUG от urllib3 ---
    fh = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(TokenMaskingFormatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s", date_fmt, token=token
    ))
    root.addHandler(fh)

    # --- Перехватываем urllib3 и направляем его ТОЛЬКО в файл ---
    urllib3_log = logging.getLogger("urllib3")
    urllib3_log.setLevel(logging.DEBUG)
    urllib3_log.propagate = False  # не пускаем в консоль
    urllib3_log.addHandler(fh)

    # Приглушаем werkzeug (Flask), чтобы не забивал лог access-строками
    logging.getLogger("werkzeug").setLevel(logging.WARNING)