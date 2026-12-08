# wb_client.py
import csv
import os
import time
import re
import logging
from typing import Dict, List, Tuple, Set

import requests
from config import WB_TOKEN, WB_CONTENT_URL, STOCKS_FILE, MARKING_FILE
from log_config import setup_logging

setup_logging(token=WB_TOKEN)
log = logging.getLogger("wb_client")

HEADERS = {"Authorization": WB_TOKEN, "Content-Type": "application/json"}

def read_stocks_from_csv(file_path: str = STOCKS_FILE) -> Tuple[Dict[str, Dict[str, int]], List[dict]]:
    """
    Читает CSV с колонками: баркод;склад;остаток
    Возвращает:
      stocks_by_warehouse: {'Основной': {barcode: qty}, 'Люберцы': {barcode: qty}}
      bad_rows: список ошибок
    """
    stocks: Dict[str, Dict[str, int]] = {"Основной": {}, "Люберцы": {}}
    bad_rows: List[dict] = []

    if not os.path.exists(file_path):
        log.warning(f"Файл {file_path} не найден.")
        return stocks, bad_rows

    try:
        with open(file_path, mode='r', encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f, delimiter=';')
            for line_no, row in enumerate(reader, start=2):
                barcode = (row.get('баркод') or '').strip()
                warehouse = (row.get('склад') or '').strip()
                raw_qty = (row.get('остаток') or '').strip()

                if not barcode:
                    bad_rows.append({'row': line_no, 'barcode': '', 'raw': raw_qty, 'reason': 'пустой баркод'})
                    continue
                if warehouse not in ("Основной", "Люберцы"):
                    bad_rows.append({'row': line_no, 'barcode': barcode, 'raw': warehouse, 'reason': 'неизвестный склад'})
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

                stocks[warehouse][barcode] = qty
    except Exception as e:
        log.exception(f"Ошибка при чтении CSV: {e}")

    return stocks, bad_rows

def parse_marking_codes(file_path: str = MARKING_FILE) -> Dict[str, List[str]]:
    """
    Читает файл с кодами маркировки.
    Возвращает {gtin: [code1, code2, ...]}.
    GTIN извлекается из строки вида: 0102002384853812219UlJ3GJhPlzJM 93YDnv
    (после '01' идут 14 цифр).
    """
    codes_by_gtin: Dict[str, List[str]] = {}
    if not os.path.exists(file_path):
        log.warning(f"Файл маркировки {file_path} не найден.")
        return codes_by_gtin

    with open(file_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            # Ищем шаблон: 01 + 14 цифр
            match = re.search(r'01(\d{14})', line)
            if match:
                gtin = match.group(1)
                # GTIN в коде маркировки обычно без ведущих нулей, баркод тоже
                # Попробуем сохранить как есть и без ведущих нулей
                codes_by_gtin.setdefault(gtin, []).append(line)
                # Дополнительно сохраним вариант без ведущих нулей, чтобы сверять с баркодом
                stripped = gtin.lstrip('0')
                if stripped and stripped != gtin:
                    codes_by_gtin.setdefault(stripped, []).append(line)
            else:
                log.warning(f"Не удалось извлечь GTIN из строки: {line[:50]}...")
    return codes_by_gtin

def get_barcodes_chrtids_vendors() -> Tuple[Dict[str, int], Dict[str, str]]:
    """
    Возвращает два словаря:
      barcode_to_chrtid: {barcode: chrtId}
      barcode_to_vendor: {barcode: vendorCode}
    """
    barcode_to_chrtid: Dict[str, int] = {}
    barcode_to_vendor: Dict[str, str] = {}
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
            resp = requests.post(url, headers=HEADERS, json=payload, timeout=30)
            if resp.status_code == 429:
                log.warning("429 от Content API, ждём 1 сек...")
                time.sleep(1)
                continue
            resp.raise_for_status()
            data = resp.json()
            cards = data.get("cards", [])
            if not cards:
                break

            for card in cards:
                vendor = card.get("vendorCode", "")
                for size in card.get("sizes", []):
                    chrt_id = size.get("chrtID")
                    for barcode in size.get("skus", []):
                        if barcode and chrt_id:
                            bc = str(barcode).strip()
                            barcode_to_chrtid[bc] = int(chrt_id)
                            if vendor:
                                barcode_to_vendor[bc] = vendor

            cursor = data.get("cursor", {})
            total = cursor.get("total", 0)
            if total < payload["settings"]["cursor"]["limit"]:
                break
            payload["settings"]["cursor"]["updatedAt"] = cursor.get("updatedAt")
            payload["settings"]["cursor"]["nmID"] = cursor.get("nmID")
            time.sleep(0.65)
        except Exception as e:
            log.error(f"Ошибка получения карточек: {e}")
            break

    log.info(f"Загружено {len(barcode_to_chrtid)} связок баркод->chrtId, {len(barcode_to_vendor)} с vendorCode.")
    return barcode_to_chrtid, barcode_to_vendor