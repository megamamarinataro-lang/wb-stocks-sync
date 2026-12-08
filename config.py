# config.py
import os
from dotenv import load_dotenv

load_dotenv()

WB_TOKEN: str = os.getenv("WB_TOKEN", "").strip()
if not WB_TOKEN:
    raise ValueError("WB_TOKEN не задан в .env")

WB_CONTENT_URL: str = os.getenv("WB_CONTENT_URL", "https://content-api.wildberries.ru").rstrip("/")
WB_MARKETPLACE_URL: str = os.getenv("WB_MARKETPLACE_URL", "https://marketplace-api.wildberries.ru").rstrip("/")
WB_COMMON_URL: str = os.getenv("WB_COMMON_URL", "https://common-api.wildberries.ru").rstrip("/")

# Склады
WB_WAREHOUSE_MAIN: int = int(os.getenv("WB_WAREHOUSE_MAIN", "196322"))      # Основной
WB_WAREHOUSE_LUBERTSY: int = int(os.getenv("WB_WAREHOUSE_LUBERTSY", "917230")) # Люберцы

BATCH_SIZE: int = int(os.getenv("BATCH_SIZE", "1000"))
STOCKS_FILE: str = os.getenv("STOCKS_FILE", "stocks.csv")
MARKING_FILE: str = os.getenv("MARKING_FILE", "коды_маркировки.txt")
MARKING_STATE_FILE: str = os.getenv("MARKING_STATE_FILE", "marking_state.json")

REQUEST_TIMEOUT: int = int(os.getenv("REQUEST_TIMEOUT", "30"))
CONTENT_API_DELAY: float = float(os.getenv("CONTENT_API_DELAY", "0.65"))
STOCKS_BATCH_DELAY: float = float(os.getenv("STOCKS_BATCH_DELAY", "0.5"))

# Артикулы, которые считаем маркированными
MARKED_VENDOR_CODES = {"TS-0340", "TS-0562"}