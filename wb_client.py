# wb_client.py
import csv
import os
import time
import requests
from typing import Dict, List, Tuple

from config import WB_TOKEN, WB_CONTENT_URL
from log_config import setup_logging

# Настраиваем логгер для этого модуля
setup_logging(token=WB_TOKEN)
import logging
log = logging.getLogger("wb_client")

HEADERS = {
    "Authorization": WB_TOKEN,
    "Content-Type": "application/json"
}

def read_stocks_from_csv(file_path: str = "stocks.csv") -> Tuple[Dict[str, int], List[dict]]:
    """
    Читает CSV с разделителем ';' и заголовком 'баркод;остаток'.
    Возвращает (stocks, bad_rows):
      stocks   — {barcode: quantity} только для корректных строк
      bad_rows — список словарей {'row': N, 'barcode': ..., 'raw': ..., 'reason': ...}
    """
    stocks: Dict[str, int] = {}
    bad_rows: List[dict] = []

    if not os.path.exists(file_path):
        log.warning(f"Файл {file_path} не найден. Возвращаю пустой список остатков.")
        return stocks, bad_rows

    try:
        with open(file_path, mode='r', encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f, delimiter=';')
            for line_no, row in enumerate(reader, start=2):
                barcode = (row.get('баркод') or '').strip()
                raw_qty = (row.get('остаток') or '').strip()

                if not barcode:
                    bad_rows.append({'row': line_no, 'barcode': '', 'raw': raw_qty, 'reason': 'пустой баркод'})
                    continue

                if raw_qty == '':
                    bad_rows.append({'row': line_no, 'barcode': barcode, 'raw': raw_qty, 'reason': 'пустой остаток'})
                    continue

                try:
                    qty = int(raw_qty)
                except ValueError:
                    bad_rows.append({'row': line_no, 'barcode': barcode, 'raw': raw_qty, 'reason': 'не целое число'})
                    continue

                if qty < 0:
                    bad_rows.append({'row': line_no, 'barcode': barcode, 'raw': raw_qty, 'reason': 'отрицательный остаток'})
                    continue

                stocks[barcode] = qty
    except Exception as e:
        log.exception(f"Ошибка при чтении CSV: {e}")

    return stocks, bad_rows


def get_barcodes_and_chrtids() -> Dict[str, int]:
    """
    Получает все баркоды и их chrtId из карточек товаров WB.
    Возвращает словарь {barcode: chrtId}.
    """
    barcode_to_chrtid: Dict[str, int] = {}
    url = f"{WB_CONTENT_URL}/content/v2/get/cards/list"
    
    payload = {
        "settings": {
            "sort": {"ascending": True},
            "cursor": {"limit": 100},
            "filter": {"withPhoto": -1}
        }
    }
    
    while True:
        try:
            response = requests.post(url, headers=HEADERS, json=payload, timeout=30)
            
            if response.status_code == 429:
                log.warning("Получен 429 от WB (Content). Ждём 1 секунду...")
                time.sleep(1)
                continue
            
            response.raise_for_status()
            data = response.json()
            
            cards = data.get("cards", [])
            if not cards:
                break
            
            for card in cards:
                sizes = card.get("sizes", [])
                for size in sizes:
                    # В учебном API (и офиц. WB) chrtID лежит внутри size
                    chrt_id = size.get("chrtID")
                    skus = size.get("skus", [])
                    for barcode in skus:
                        if barcode and chrt_id:
                            barcode_to_chrtid[str(barcode).strip()] = int(chrt_id)
            
            cursor = data.get("cursor", {})
            total = cursor.get("total", 0)
            
            if total < payload["settings"]["cursor"]["limit"]:
                break
            
            payload["settings"]["cursor"]["updatedAt"] = cursor.get("updatedAt")
            payload["settings"]["cursor"]["nmID"] = cursor.get("nmID")
            time.sleep(0.65)
            
        except requests.exceptions.RequestException as e:
            log.error(f"Ошибка при запросе к WB Content API: {e}")
            break
            
    log.info(f"Получено {len(barcode_to_chrtid)} связок баркод -> chrtId из WB.")
    return barcode_to_chrtid