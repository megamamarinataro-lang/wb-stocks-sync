# stocks_sync.py
import time
import random
import logging
from datetime import datetime, timezone
from typing import Dict, Set, List, Tuple, Optional

import requests

from config import (
    WB_TOKEN, WB_MARKETPLACE_URL, WB_WAREHOUSE_ID,
    BATCH_SIZE, STOCKS_FILE, REQUEST_TIMEOUT, STOCKS_BATCH_DELAY,
)
from wb_client import read_stocks_from_csv, get_barcodes_and_chrtids
from log_config import setup_logging

# Инициализация логов
setup_logging(token=WB_TOKEN)
log = logging.getLogger("stocks_sync")

HEADERS = {
    "Authorization": WB_TOKEN,
    "Content-Type": "application/json",
}

# ---------- Health state ----------
health: Dict = {
    "status": "unknown",
    "last_sync_at": None,
    "last_success_at": None,
    "last_error": None,
    "total_skus": 0,
    "updated_skus": 0,
    "zeroed_skus": 0,
    "batches_total": 0,
    "batches_failed": 0,
    "http_400_count": 0,
    "http_429_count": 0,
    "warehouse_id": WB_WAREHOUSE_ID,
    "problem_barcodes": [],
    "csv_bad_rows": [],
    "csv_bad_count": 0,
    "not_found_barcodes": [],  # <-- НОВОЕ ПОЛЕ
}

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def _request_with_retry(method: str, url: str, max_attempts: int = 5, **kwargs) -> requests.Response:
    last_resp = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.request(method, url, headers=HEADERS, timeout=REQUEST_TIMEOUT, **kwargs)
        except requests.RequestException as e:
            log.error("Сетевая ошибка (попытка %d/%d): %s", attempt, max_attempts, e)
            health["last_error"] = f"network: {e}"
            if attempt == max_attempts:
                raise
            time.sleep(2 ** (attempt - 1))
            continue

        if resp.status_code != 429:
            return resp

        last_resp = resp
        health["http_429_count"] += 1

        retry_after = resp.headers.get("X-Ratelimit-Retry")
        base = float(retry_after) if retry_after else 2.0 ** (attempt - 1)
        wait = base + base * random.uniform(0, 0.25)
        
        log.warning("429 от WB (попытка %d/%d). Ждём %.1f с", attempt, max_attempts, wait)
        time.sleep(wait)

    log.error("429 не ушёл после %d попыток", max_attempts)
    return last_resp

def _push_batch(batch: List[Dict[str, int]]) -> Tuple[bool, str, List[str]]:
    url = f"{WB_MARKETPLACE_URL}/api/v3/stocks/{WB_WAREHOUSE_ID}"
    payload = {"stocks": batch}
    # Для отчета собираем исходные баркоды (даже если в batch ушел chrtId)
    batch_barcodes = [str(item.get("barcode", item.get("sku"))) for item in batch]

    try:
        resp = _request_with_retry("PUT", url, json=payload)
    except requests.RequestException as e:
        return False, f"network: {e}", batch_barcodes

    if resp.status_code in (200, 204):
        log.info("Батч %d SKU отправлен успешно (HTTP %d)", len(batch), resp.status_code)
        return True, "", []

    if resp.status_code == 400:
        health["http_400_count"] += 1
        body_preview = resp.text[:2000]
        log.error("400 Bad Request. Батч %d SKU. Ответ: %s", len(batch), body_preview)
        try:
            err_json = resp.json()
            msg = err_json.get("message") or err_json.get("code") or resp.text[:500]
            bad = err_json.get("data") or err_json.get("skus") or err_json.get("errors")
            if isinstance(bad, list) and bad:
                extracted = [str(i.get("sku") or i.get("barcode")) for i in bad if isinstance(i, dict)]
                if extracted:
                    return False, f"400: {msg}", extracted
        except ValueError:
            msg = resp.text[:500]
        return False, f"400: {msg}", batch_barcodes

    log.error("HTTP %d. Батч %d SKU. Ответ: %s", resp.status_code, len(batch), resp.text[:1000])
    return False, f"HTTP {resp.status_code}: {resp.text[:500]}", batch_barcodes


def sync_stocks() -> Dict:
    health.update({
        "status": "running", "last_sync_at": _now_iso(), "last_error": None,
        "total_skus": 0, "updated_skus": 0, "zeroed_skus": 0,
        "batches_total": 0, "batches_failed": 0, "http_400_count": 0,
        "http_429_count": 0, "problem_barcodes": [], "csv_bad_rows": [], 
        "csv_bad_count": 0, "not_found_barcodes": [],
    })
    log.info("=== Старт синхронизации (склад %s) ===", WB_WAREHOUSE_ID)

    # 1. Локальные остатки
    try:
        csv_stocks, bad_rows = read_stocks_from_csv(STOCKS_FILE)
    except Exception as e:
        log.exception("Не удалось прочитать CSV: %s", e)
        csv_stocks, bad_rows = {}, []

    health["csv_bad_rows"] = bad_rows
    health["csv_bad_count"] = len(bad_rows)
    log.info("Из CSV прочитано %d баркодов, битых строк: %d", len(csv_stocks), len(bad_rows))
    for bad in bad_rows:
        log.warning("Битый CSV, строка %s: баркод=%r, остаток=%r (%s)",
                    bad['row'], bad['barcode'], bad['raw'], bad['reason'])

    # 2. Баркоды из WB
    try:
        wb_map = get_barcodes_and_chrtids()
    except Exception as e:
        log.exception("Не удалось получить баркоды из WB: %s", e)
        health["status"] = "error"
        health["last_error"] = f"wb_client: {e}"
        return health
    
    log.info("Из карточек WB получено %d баркодов", len(wb_map))

    # 3. Формируем список обновлений
    updates = []
    not_found = set()  # <-- Собираем баркоды, которых нет в WB

    for barcode, qty in csv_stocks.items():
        if barcode in wb_map:
            updates.append({
                "chrtId": wb_map[barcode],
                "amount": qty,
                "barcode": barcode
            })
        else:
            not_found.add(barcode)
            log.warning("Баркод %s из CSV не найден в карточках WB!", barcode)

    health["not_found_barcodes"] = sorted(not_found)

    # Битые баркоды не трогаем
    bad_barcodes = {b['barcode'] for b in bad_rows if b['barcode']}

    # Обнуляем те, что есть в WB, нет в CSV и не являются битыми
    csv_keys = set(csv_stocks.keys())
    to_zero = set(wb_map.keys()) - csv_keys - bad_barcodes
    
    for barcode in to_zero:
        updates.append({
            "chrtId": wb_map[barcode],
            "amount": 0,
            "barcode": barcode
        })

    health["total_skus"] = len(updates)
    health["zeroed_skus"] = len(to_zero)
    log.info("К обновлению: %d SKU (из них обнулить: %d)", len(updates), len(to_zero))

    if not updates:
        log.info("Нечего обновлять — синхронизация завершена")
        health["status"] = "ok"
        health["last_success_at"] = _now_iso()
        return health

    # 4. Батчи
    failed_batches = 0
    problem_set = set()

    for i in range(0, len(updates), BATCH_SIZE):
        batch = updates[i : i + BATCH_SIZE]
        health["batches_total"] += 1
        
        ok, err, problem_skus = _push_batch(batch)

        if ok:
            health["updated_skus"] += len(batch)
        else:
            failed_batches += 1
            health["batches_failed"] += 1
            health["last_error"] = err
            problem_set.update(problem_skus)

        if i + BATCH_SIZE < len(updates):
            time.sleep(STOCKS_BATCH_DELAY)

    health["problem_barcodes"] = sorted(problem_set)

    # 5. Итог
    if failed_batches == 0:
        health["status"] = "ok"
        health["last_success_at"] = _now_iso()
        log.info("=== Синхронизация завершена успешно: %d SKU ===", health["updated_skus"])
    elif health["updated_skus"] > 0:
        health["status"] = "degraded"
        log.warning("=== Завершено частично: %d/%d SKU, ошибок: %d ===", health["updated_skus"], health["total_skus"], failed_batches)
    else:
        health["status"] = "error"
        log.error("=== Синхронизация провалена: все батчи упали ===")

    return health

if __name__ == "__main__":
    import json
    result = sync_stocks()
    print(json.dumps(result, ensure_ascii=False, indent=2))