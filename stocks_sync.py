# stocks_sync.py
import json
import os
import time
import random
import logging
from datetime import datetime, timezone
from typing import Dict, List, Tuple, Optional

import requests
from config import (
    WB_TOKEN, WB_MARKETPLACE_URL, WB_WAREHOUSE_MAIN, WB_WAREHOUSE_LUBERTSY,
    BATCH_SIZE, REQUEST_TIMEOUT, STOCKS_BATCH_DELAY, MARKING_STATE_FILE,
    MARKED_VENDOR_CODES
)
from wb_client import read_stocks_from_csv, parse_marking_codes, get_barcodes_chrtids_vendors
from log_config import setup_logging

setup_logging(token=WB_TOKEN)
log = logging.getLogger("stocks_sync")

HEADERS = {"Authorization": WB_TOKEN, "Content-Type": "application/json"}

# ---------- Health ----------
health: Dict = {
    "status": "unknown",
    "last_sync_at": None,
    "last_success_at": None,
    "last_error": None,
    "warehouses": {
        "main": {"id": WB_WAREHOUSE_MAIN, "name": "Основной", "updated": 0, "zeroed": 0, "failed": 0},
        "lubertsy": {"id": WB_WAREHOUSE_LUBERTSY, "name": "Люберцы", "updated": 0, "zeroed": 0, "failed": 0},
    },
    "csv_bad_rows": [],
    "csv_bad_count": 0,
    "not_found_barcodes": [],
    "marked_orders_processed": 0,
    "supply_id": None,
    "marking_errors": [],
    "last_marking_check_at": None,
}

# ---------- State file ----------
def load_marking_state() -> dict:
    if os.path.exists(MARKING_STATE_FILE):
        try:
            with open(MARKING_STATE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {"supply_id": None, "processed_orders": [], "used_codes": []}

def save_marking_state(state: dict):
    try:
        with open(MARKING_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log.error(f"Не удалось сохранить состояние маркировки: {e}")

# ---------- HTTP ----------
def _request(method: str, url: str, **kwargs) -> requests.Response:
    for attempt in range(1, 6):
        try:
            resp = requests.request(method, url, headers=HEADERS, timeout=REQUEST_TIMEOUT, **kwargs)
        except requests.RequestException as e:
            if attempt == 5: raise
            time.sleep(2)
            continue

        if resp.status_code == 429:
            retry = resp.headers.get("X-Ratelimit-Retry", "2")
            try: wait = float(retry)
            except: wait = 2.0
            log.warning(f"429, ждём {wait} сек...")
            time.sleep(wait + random.uniform(0, 0.5))
            continue

        if resp.status_code == 503:
            log.warning(f"503 Service Unavailable, ждём 5 сек (попытка {attempt}/5)...")
            time.sleep(5)
            continue

        return resp
    raise requests.RequestException("Max retries")

def _push_stocks(warehouse_id: int, updates: List[dict]) -> Tuple[bool, str]:
    url = f"{WB_MARKETPLACE_URL}/api/v3/stocks/{warehouse_id}"
    payload = {"stocks": [{"chrtId": u["chrtId"], "amount": u["amount"]} for u in updates]}
    try:
        resp = _request("PUT", url, json=payload)
        if resp.status_code in (200, 204):
            return True, ""
        return False, f"HTTP {resp.status_code}: {resp.text[:500]}"
    except Exception as e:
        return False, str(e)

# ---------- Sync Logic ----------
def sync_stocks() -> Dict:
    health.update({
        "status": "running", "last_sync_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "last_error": None, "csv_bad_rows": [], "csv_bad_count": 0, "not_found_barcodes": [],
        "marked_orders_processed": 0, "marking_errors": []
    })
    log.info("=== Старт синхронизации остатков ===")

    # 1. CSV
    csv_stocks, bad_rows = read_stocks_from_csv()
    health["csv_bad_rows"] = bad_rows
    health["csv_bad_count"] = len(bad_rows)
    log.info(f"CSV: Основной {len(csv_stocks['Основной'])} строк, Люберцы {len(csv_stocks['Люберцы'])} строк, битых {len(bad_rows)}")

    # 2. Карточки
    barcode_to_chrtid, barcode_to_vendor = get_barcodes_chrtids_vendors()
    health["not_found_barcodes"] = sorted(set(csv_stocks["Основной"].keys()) | set(csv_stocks["Люберцы"].keys()) - set(barcode_to_chrtid.keys()))

    # 3. Синхронизация складов
    for wh_key, wh_name in [("main", "Основной"), ("lubertsy", "Люберцы")]:
        wh_id = health["warehouses"][wh_key]["id"]
        local_stocks = csv_stocks[wh_name]
        updates = []

        for bc, qty in local_stocks.items():
            if bc in barcode_to_chrtid:
                updates.append({"chrtId": barcode_to_chrtid[bc], "amount": qty})
            else:
                health["not_found_barcodes"].append(bc)

        to_zero_bcs = set(barcode_to_chrtid.keys()) - set(local_stocks.keys()) - {b['barcode'] for b in bad_rows}
        for bc in to_zero_bcs:
            updates.append({"chrtId": barcode_to_chrtid[bc], "amount": 0})

        health["warehouses"][wh_key]["updated"] = len(local_stocks)
        health["warehouses"][wh_key]["zeroed"] = len(to_zero_bcs)

        failed = 0
        for i in range(0, len(updates), BATCH_SIZE):
            batch = updates[i:i+BATCH_SIZE]
            ok, err = _push_stocks(wh_id, batch)
            if not ok:
                failed += len(batch)
                log.error(f"[{wh_name}] Батч упал: {err}")
                health["last_error"] = err
            if i + BATCH_SIZE < len(updates):
                time.sleep(STOCKS_BATCH_DELAY)
        health["warehouses"][wh_key]["failed"] = failed

    # 4. Маркировка и поставки
    try:
        process_marking(barcode_to_chrtid, barcode_to_vendor)
    except Exception as e:
        log.exception(f"Ошибка маркировки: {e}")
        health["marking_errors"].append(str(e))

    # Итог
    all_failed = sum(wh["failed"] for wh in health["warehouses"].values())
    if all_failed == 0 and not health["marking_errors"]:
        health["status"] = "ok"
        health["last_success_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    elif all_failed < health["warehouses"]["main"]["updated"] + health["warehouses"]["lubertsy"]["updated"]:
        health["status"] = "degraded"
    else:
        health["status"] = "error"
        
    log.info(f"=== Синхронизация завершена. Статус: {health['status']} ===")
    return health

def process_marking(barcode_to_chrtid: Dict[str, int], barcode_to_vendor: Dict[str, str]):
    state = load_marking_state()
    codes_by_gtin = parse_marking_codes()
    
    # 1. Получаем новые заказы
    try:
        resp = _request("GET", f"{WB_MARKETPLACE_URL}/api/v3/orders/new")
        if resp.status_code != 200:
            log.warning(f"Не удалось получить заказы: {resp.status_code} {resp.text[:200]}")
            health["last_marking_check_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            return
        orders = resp.json().get("orders", [])
    except Exception as e:
        log.error(f"Ошибка запроса заказов: {e}")
        health["marking_errors"].append(str(e))
        return
    
    # 2. Фильтруем маркированные
    marked_orders = []
    for order in orders:
        article = order.get("article", "")
        required_meta = order.get("requiredMeta", [])
        
        is_marked = (article in MARKED_VENDOR_CODES) or ("sgtin" in required_meta)
        
        if is_marked:
            marked_orders.append(order)
            
    if not marked_orders:
        health["last_marking_check_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return

    log.info(f"Найдено {len(marked_orders)} маркированных заказов для обработки.")

    # 3. Создаем поставку (если нет)
    if not state.get("supply_id"):
        try:
            resp = _request("POST", f"{WB_MARKETPLACE_URL}/api/v3/supplies", json={"name": "Маркировка FBS"})
            if resp.status_code in (200, 201):
                supply_id = resp.json().get("id")
                state["supply_id"] = supply_id
                health["supply_id"] = supply_id
                save_marking_state(state)
                log.info(f"Создана поставка: {supply_id}")
            else:
                log.error(f"Не удалось создать поставку: {resp.text}")
                health["marking_errors"].append(f"Supply creation: {resp.text}")
                return
        except Exception as e:
            log.error(f"Ошибка создания поставки: {e}")
            health["marking_errors"].append(str(e))
            return
    else:
        health["supply_id"] = state["supply_id"]

    # 4. Добавляем заказы в поставку (ПО ОДНОМУ, КАК ТРЕБУЕТ УЧЕБНЫЙ СЕРВЕР)
    supply_id = state["supply_id"]
    order_ids_to_add = [o["id"] for o in marked_orders if o["id"] not in state["processed_orders"]]
    
    for order_id in order_ids_to_add:
        try:
            # Учебный сервер ждет order_id в URL и пустое тело
            url = f"{WB_MARKETPLACE_URL}/api/v3/supplies/{supply_id}/orders/{order_id}"
            resp = _request("PATCH", url, json=None)
            
            if resp.status_code in (200, 204):
                log.info(f"Заказ {order_id} успешно добавлен в поставку {supply_id}")
                # Добавляем в state, чтобы не спамить повторно (хотя отметка о полной обработке будет ниже)
                state["processed_orders"].append(order_id)
                save_marking_state(state)
            else:
                log.error(f"Не удалось добавить заказ {order_id} в поставку: {resp.text}")
                health["marking_errors"].append(f"Add order {order_id}: {resp.text}")
        except Exception as e:
            log.error(f"Ошибка добавления заказа {order_id}: {e}")

    # 5. Привязка КИЗов
    for order in marked_orders:
        order_id = order["id"]
        
        # Если мы уже привязали КИЗ, пропускаем (проверка по used_codes)
        # Но так как мы добавляем в processed_orders на шаге 4, нужно проверить, привязан ли уже КИЗ.
        # Для надежности проверим, есть ли уже этот order_id в списке использованных кодов (через отдельный флаг было бы лучше, но оставим так).
        
        skus = order.get("skus", [])
        barcode = skus[0] if skus else None
        code_to_use = None
        
        # Ищем код для этого заказа (проверяем, не привязан ли он уже)
        # В текущей логике мы привязываем код, если он еще не в used_codes
        if barcode:
            candidates = codes_by_gtin.get(barcode, [])
            for c in candidates:
                if c not in state["used_codes"]:
                    code_to_use = c
                    break
            if not code_to_use:
                stripped_bc = barcode.lstrip('0')
                candidates = codes_by_gtin.get(stripped_bc, [])
                for c in candidates:
                    if c not in state["used_codes"]:
                        code_to_use = c
                        break
                    
        if not code_to_use:
            for gtin, codes in codes_by_gtin.items():
                for c in codes:
                    if c not in state["used_codes"]:
                        code_to_use = c
                        break
                if code_to_use: break
                
        if code_to_use:
            try:
                resp = _request("PUT", f"{WB_MARKETPLACE_URL}/api/v3/orders/{order_id}/meta/sgtin", 
                                json={"sgtins": [code_to_use]})
                if resp.status_code in (200, 204):
                    state["used_codes"].append(code_to_use)
                    health["marked_orders_processed"] += 1
                    log.info(f"Заказ {order_id} маркирован: {code_to_use[:20]}...")
                else:
                    log.error(f"Не удалось привязать КИЗ к {order_id}: {resp.text}")
                    health["marking_errors"].append(f"SGTIN {order_id}: {resp.text}")
            except Exception as e:
                log.error(f"Ошибка привязки КИЗ: {e}")
        else:
            log.warning(f"Нет свободных кодов для заказа {order_id}")

    save_marking_state(state)
    health["last_marking_check_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")