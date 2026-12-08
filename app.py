# app.py
import argparse
import threading
import time
import logging
from datetime import datetime, timezone
from flask import Flask, render_template_string, jsonify, redirect, url_for

from stocks_sync import sync_stocks, health

# ---------- Логирование ----------
from log_config import setup_logging

log = logging.getLogger("app")

app = Flask(__name__)

# ---------- HTML шаблон страницы статуса ----------
STATUS_HTML = """
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>WB Stocks Sync — Статус</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 40px; background: #f5f5f5; color: #333; }
        .container { max-width: 900px; margin: 0 auto; }
        h1 { font-size: 24px; margin-bottom: 20px; }
        .card { background: #fff; border-radius: 8px; padding: 20px; margin-bottom: 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
        .status-badge { display: inline-block; padding: 4px 12px; border-radius: 12px; font-weight: 600; font-size: 14px; }
        .status-ok { background: #d4edda; color: #155724; }
        .status-degraded { background: #fff3cd; color: #856404; }
        .status-error { background: #f8d7da; color: #721c24; }
        .status-running { background: #cce5ff; color: #004085; }
        .status-unknown { background: #e2e3e5; color: #383d41; }
        .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
        .metric { padding: 8px 0; }
        .metric-label { font-size: 13px; color: #666; }
        .metric-value { font-size: 18px; font-weight: 600; margin-top: 2px; }
        .barcode-list { font-family: monospace; font-size: 13px; background: #f8f9fa; padding: 12px; border-radius: 4px; max-height: 200px; overflow-y: auto; white-space: pre-wrap; word-break: break-all; }
        .btn { display: inline-block; padding: 10px 24px; background: #007bff; color: #fff; border: none; border-radius: 6px; font-size: 15px; cursor: pointer; text-decoration: none; }
        .btn:hover { background: #0056b3; }
        .btn:disabled { background: #ccc; cursor: not-allowed; }
        .footer { margin-top: 30px; font-size: 12px; color: #999; }
        .error-text { color: #dc3545; font-size: 13px; margin-top: 8px; }
    </style>
</head>
<body>
<div class="container">
    <h1>🔄 WB Stocks Sync — Статус</h1>

    <div class="card">
        <div style="display: flex; justify-content: space-between; align-items: center;">
            <div>
                <span class="metric-label">Статус</span><br>
                <span class="status-badge status-{{ health.status }}">{{ health.status | upper }}</span>
            </div>
            <a href="/run-once" class="btn" onclick="this.disabled=true; this.textContent='Запуск...'; this.click();">▶ Запустить один проход сейчас</a>
        </div>
        {% if health.last_error %}
        <div class="error-text">⚠ {{ health.last_error }}</div>
        {% endif %}
    </div>

    <div class="card">
        <div class="grid">
            <div class="metric">
                <div class="metric-label">Последний живой отклик</div>
                <div class="metric-value">{{ health.last_sync_at or '—' }}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Последний успешный проход</div>
                <div class="metric-value">{{ health.last_success_at or '—' }}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Обновлено SKU</div>
                <div class="metric-value">{{ health.updated_skus }} / {{ health.total_skus }}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Не прошло (батчей)</div>
                <div class="metric-value">{{ health.batches_failed }} / {{ health.batches_total }}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Обнулено SKU</div>
                <div class="metric-value">{{ health.zeroed_skus }}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Склад</div>
                <div class="metric-value">{{ health.warehouse_id }}</div>
            </div>
        </div>
    </div>
        {% if health.csv_bad_count %}
    <div class="card">
        <div class="metric-label" style="margin-bottom: 8px; color: #856404;">
            ⚠ Битые строки CSV: {{ health.csv_bad_count }}
            <span style="color:#999; font-weight:400;">(не отправлены и не обнулены)</span>
        </div>
        <table style="width:100%; border-collapse: collapse; font-size: 13px;">
            <thead>
                <tr style="text-align:left; border-bottom:1px solid #ddd;">
                    <th style="padding:4px 8px;">Строка</th>
                    <th style="padding:4px 8px;">Баркод</th>
                    <th style="padding:4px 8px;">Значение</th>
                    <th style="padding:4px 8px;">Причина</th>
                </tr>
            </thead>
            <tbody>
            {% for b in health.csv_bad_rows %}
                <tr style="border-bottom:1px solid #f0f0f0;">
                    <td style="padding:4px 8px;">{{ b.row }}</td>
                    <td style="padding:4px 8px; font-family: monospace;">{{ b.barcode or '—' }}</td>
                    <td style="padding:4px 8px; font-family: monospace;">{{ b.raw or '∅' }}</td>
                    <td style="padding:4px 8px;">{{ b.reason }}</td>
                </tr>
            {% endfor %}
            </tbody>
        </table>
    </div>
    {% endif %}

    {% if health.not_found_barcodes %}
    <div class="card">
        <div class="metric-label" style="margin-bottom: 8px; color: #856404;">
            ⚠ Нет в карточках WB: {{ health.not_found_barcodes | length }}
            <span style="color:#999; font-weight:400;">(есть в CSV, но отсутствуют на WB)</span>
        </div>
        <div class="barcode-list" style="background: #fff3cd; padding: 12px; border-radius: 4px;">
            {{ health.not_found_barcodes | join('\n') }}
        </div>
    </div>
    {% endif %}

    {% if health.get('problem_barcodes') %}
    <div class="card">
        <div class="metric-label" style="margin-bottom: 8px;">Проблемные баркоды ({{ health.problem_barcodes | length }})</div>
        <div class="barcode-list">{{ health.problem_barcodes | join('\n') }}</div>
    </div>
    {% endif %}

    <div class="footer">
        Сервис синхронизации остатков WB · Автообновление страницы каждые 10 секунд
    </div>
</div>
<script>
    setTimeout(function(){ location.reload(); }, 10000);
</script>
</body>
</html>
"""


# ---------- Маршруты ----------
@app.route("/")
def index():
    """Страница статуса."""
    return render_template_string(STATUS_HTML, health=health)


@app.route("/health")
def health_json():
    """JSON-эндпоинт для мониторинга."""
    return jsonify({
        "status": health["status"],
        "last_sync_at": health["last_sync_at"],
        "last_success_at": health["last_success_at"],
        "last_error": health["last_error"],
        "total_skus": health["total_skus"],
        "updated_skus": health["updated_skus"],
        "zeroed_skus": health["zeroed_skus"],
        "batches_total": health["batches_total"],
        "batches_failed": health["batches_failed"],
        "http_400_count": health["http_400_count"],
        "http_429_count": health["http_429_count"],
        "warehouse_id": health["warehouse_id"],
        "problem_barcodes": health["problem_barcodes"],
        "csv_bad_count": health["csv_bad_count"],
        "csv_bad_rows": health["csv_bad_rows"],
        "not_found_barcodes": health["not_found_barcodes"],

})
    


@app.route("/run-once")
def run_once():
    """Запускает один проход синхронизации в фоновом потоке и редиректит обратно."""
    def _run():
        try:
            sync_stocks()
        except Exception as e:
            log.exception("Ошибка при ручном запуске: %s", e)
            health["status"] = "error"
            health["last_error"] = str(e)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return redirect(url_for("index"))


# ---------- Фоновый цикл ----------
def _background_loop(interval_seconds: int = 60):
    """Бесконечный цикл: синхронизация раз в interval_seconds."""
    log.info("Фоновый цикл запущен, интервал: %d сек", interval_seconds)
    # Небольшая задержка при старте, чтобы Flask успел подняться
    time.sleep(2)
    while True:
        try:
            log.info("--- Плановый проход синхронизации ---")
            sync_stocks()
        except Exception as e:
            log.exception("Необработанная ошибка в фоновом цикле: %s", e)
            health["status"] = "error"
            health["last_error"] = str(e)
        log.info("Следующий проход через %d сек", interval_seconds)
        time.sleep(interval_seconds)


# ---------- Точка входа ----------

if __name__ == "__main__":
    from config import WB_TOKEN
    setup_logging(token=WB_TOKEN)

    parser = argparse.ArgumentParser(description="WB Stocks Sync Service")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Выполнить один проход синхронизации и завершиться",
    )
    args = parser.parse_args()

    if args.once:
        log.info("=== Режим --once: один проход ===")
        result = sync_stocks()
        log.info("=== Результат: %s ===", result["status"])
        if result["last_error"]:
            log.error("Ошибка: %s", result["last_error"])
        # Код возврата: 0 если ok, 1 если degraded/error
        exit(0 if result["status"] == "ok" else 1)
    else:
        log.info("=== Режим сервера: фоновый цикл раз в минуту + веб-страница ===")
        bg_thread = threading.Thread(target=_background_loop, args=(60,), daemon=True)
        bg_thread.start()
        app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)