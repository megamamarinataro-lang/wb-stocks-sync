# app.py
import argparse
import threading
import time
import logging
from flask import Flask, render_template_string, jsonify, redirect, url_for

from stocks_sync import sync_stocks, health
from log_config import setup_logging
from config import WB_TOKEN

setup_logging(token=WB_TOKEN)
log = logging.getLogger("app")
app = Flask(__name__)

STATUS_HTML = """
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <title>WB FBS Orchestrator</title>
    <style>
        body { font-family: sans-serif; margin: 40px; background: #f5f5f5; }
        .container { max-width: 1000px; margin: 0 auto; }
        .card { background: #fff; border-radius: 8px; padding: 20px; margin-bottom: 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
        .status-ok { background: #d4edda; color: #155724; padding: 4px 12px; border-radius: 12px; font-weight: bold; }
        .status-degraded { background: #fff3cd; color: #856404; padding: 4px 12px; border-radius: 12px; font-weight: bold; }
        .status-error { background: #f8d7da; color: #721c24; padding: 4px 12px; border-radius: 12px; font-weight: bold; }
        .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
        .metric { padding: 8px 0; }
        .metric-label { font-size: 13px; color: #666; }
        .metric-value { font-size: 18px; font-weight: 600; margin-top: 2px; }
        .badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; margin-left: 8px; }
        .barcode-list { font-family: monospace; font-size: 13px; background: #f8f9fa; padding: 12px; border-radius: 4px; max-height: 150px; overflow-y: auto; white-space: pre-wrap; }
        .error-text { color: #dc3545; font-size: 13px; margin-top: 8px; }
    </style>
</head>
<body>
<div class="container">
    <h1>🔄 WB FBS Orchestrator</h1>

    <div class="card">
        <div style="display: flex; justify-content: space-between; align-items: center;">
            <div>
                <span class="metric-label">Статус</span><br>
                <span class="status-{{ health.status }}">{{ health.status | upper }}</span>
            </div>
            <a href="/run-once" class="btn" style="padding:10px 24px; background:#007bff; color:#fff; text-decoration:none; border-radius:6px;">▶ Запустить проход</a>
        </div>
        {% if health.last_error %}
        <div class="error-text">⚠ {{ health.last_error }}</div>
        {% endif %}
    </div>

    <div class="card">
        <div class="grid">
            <div class="metric">
                <div class="metric-label">Последний успешный проход</div>
                <div class="metric-value">{{ health.last_success_at or '—' }}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Маркированных заказов обработано</div>
                <div class="metric-value">{{ health.marked_orders_processed }}</div>
            </div>
        </div>
    </div>

    <div class="card">
        <h3>📦 Склады</h3>
        <div class="grid">
            <div class="metric">
                <div class="metric-label">Основной ({{ health.warehouses.main.id }})</div>
                <div class="metric-value">Обновлено: {{ health.warehouses.main.updated }}, Обнулено: {{ health.warehouses.main.zeroed }}</div>
                {% if health.warehouses.main.failed > 0 %}
                    <div class="error-text">Ошибок: {{ health.warehouses.main.failed }}</div>
                {% endif %}
            </div>
            <div class="metric">
                <div class="metric-label">Люберцы ({{ health.warehouses.lubertsy.id }})</div>
                <div class="metric-value">Обновлено: {{ health.warehouses.lubertsy.updated }}, Обнулено: {{ health.warehouses.lubertsy.zeroed }}</div>
                {% if health.warehouses.lubertsy.failed > 0 %}
                    <div class="error-text">Ошибок: {{ health.warehouses.lubertsy.failed }}</div>
                {% endif %}
            </div>
        </div>
    </div>

    <div class="card">
        <h3>🏷️ Маркировка</h3>
        <div class="grid">
            <div class="metric">
                <div class="metric-label">ID поставки</div>
                <div class="metric-value">{{ health.supply_id or 'Не создана' }}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Последняя проверка заказов</div>
                <div class="metric-value">{{ health.last_marking_check_at or '—' }}</div>
            </div>
        </div>
        {% if health.marking_errors %}
            <div class="error-text">Ошибки: {{ health.marking_errors | join(', ') }}</div>
        {% endif %}
    </div>

    {% if health.csv_bad_count %}
    <div class="card">
        <div class="metric-label">⚠ Битые строки CSV: {{ health.csv_bad_count }}</div>
        <table style="width:100%; font-size:13px; margin-top:8px;">
            <tr><th>Строка</th><th>Баркод</th><th>Значение</th><th>Причина</th></tr>
            {% for b in health.csv_bad_rows %}
            <tr><td>{{ b.row }}</td><td>{{ b.barcode }}</td><td>{{ b.raw or '∅' }}</td><td>{{ b.reason }}</td></tr>
            {% endfor %}
        </table>
    </div>
    {% endif %}

    {% if health.not_found_barcodes %}
    <div class="card">
        <div class="metric-label" style="color:#856404;">⚠ Нет в карточках WB: {{ health.not_found_barcodes | length }}</div>
        <div class="barcode-list" style="background:#fff3cd;">{{ health.not_found_barcodes | join('\n') }}</div>
    </div>
    {% endif %}
</div>
</body>
</html>
"""

@app.route("/")
def index():
    return render_template_string(STATUS_HTML, health=health)

@app.route("/health")
def health_json():
    return jsonify(health)

@app.route("/run-once")
def run_once():
    def _run():
        try: sync_stocks()
        except Exception as e: log.exception(e)
    threading.Thread(target=_run, daemon=True).start()
    return redirect(url_for("index"))

def _background_loop(interval=60):
    time.sleep(2)
    while True:
        try:
            sync_stocks()
        except Exception as e:
            log.exception(f"Критическая ошибка в цикле: {e}")
        time.sleep(interval)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    if args.once:
        result = sync_stocks()
        exit(0 if result["status"] == "ok" else 1)
    else:
        threading.Thread(target=_background_loop, daemon=True).start()
        app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)