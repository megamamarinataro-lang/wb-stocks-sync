# config.py
import os
from dotenv import load_dotenv

# Загружаем переменные из .env (файл лежит в корне проекта)
load_dotenv()

# --- Токен ---
WB_TOKEN: str = os.getenv("WB_TOKEN", "").strip()
if not WB_TOKEN:
    raise ValueError("WB_TOKEN не задан в .env — без него запросы к WB невозможны.")

# --- URL-ы API (с дефолтами на случай отсутствия в .env) ---
WB_CONTENT_URL: str = os.getenv(
    "WB_CONTENT_URL", "https://content-api.wildberries.ru"
).rstrip("/")

WB_MARKETPLACE_URL: str = os.getenv(
    "WB_MARKETPLACE_URL", "https://marketplace-api.wildberries.ru"
).rstrip("/")

WB_COMMON_URL: str = os.getenv(
    "WB_COMMON_URL", "https://common-api.wildberries.ru"
).rstrip("/")

# --- Склад ---
# Заказчик уточнил: обновляем строго склад 196322 (Основной),
# второй склад (917230) не трогаем.
# Значение из .env имеет приоритет, но по умолчанию — 196322.
WB_WAREHOUSE_ID: int = int(os.getenv("WB_WAREHOUSE_ID", "196322"))

# --- Размер пачки для запросов обновления остатков ---
# Лимит WB на один запрос PUT /api/v3/stocks/{warehouseId} — 1000 SKU.
BATCH_SIZE: int = int(os.getenv("BATCH_SIZE", "1000"))

# --- Дополнительные настройки (не из .env, но полезные) ---
# Путь к файлу с остатками
STOCKS_FILE: str = os.getenv("STOCKS_FILE", "stocks.csv")

# Таймаут HTTP-запросов (сек)
REQUEST_TIMEOUT: int = int(os.getenv("REQUEST_TIMEOUT", "30"))

# Пауза между запросами к Content API (мс) — чтобы не ловить 429
CONTENT_API_DELAY: float = float(os.getenv("CONTENT_API_DELAY", "0.65"))

# Пауза между батчами обновления остатков (сек)
STOCKS_BATCH_DELAY: float = float(os.getenv("STOCKS_BATCH_DELAY", "0.5"))


if __name__ == "__main__":
    # Небольшая самопроверка при запуске `python config.py`
    print("Конфигурация загружена:")
    print(f"  WB_TOKEN:        {'*' * 8 + WB_TOKEN[-4:] if WB_TOKEN else '<не задан>'}")
    print(f"  WB_CONTENT_URL:  {WB_CONTENT_URL}")
    print(f"  WB_MARKETPLACE_URL: {WB_MARKETPLACE_URL}")
    print(f"  WB_COMMON_URL:   {WB_COMMON_URL}")
    print(f"  WB_WAREHOUSE_ID: {WB_WAREHOUSE_ID}")
    print(f"  BATCH_SIZE:      {BATCH_SIZE}")
    print(f"  STOCKS_FILE:     {STOCKS_FILE}")