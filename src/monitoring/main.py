import json
import logging
import signal
import threading
import time
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
from prometheus_client import Counter, Gauge, start_http_server
from psycopg.rows import dict_row

from src.common.config import get_settings
from src.common.files import parameters
from src.common.logging import configure_logging
from src.common.schema import NUMERIC_FEATURES
from src.monitoring.drift import evaluate

STATUS = Gauge("equipment_drift_data_sufficient", "Достаточность выборки")
DRIFT = Gauge("equipment_dataset_drift", "Общий дрейф")
SHARE = Gauge("equipment_drift_share", "Доля признаков с дрейфом")
SCORE = Gauge("equipment_feature_drift_score", "Расстояние распределений", ["feature"])
FLAG = Gauge("equipment_feature_drift", "Дрейф признака", ["feature"])
LAST = Gauge("equipment_drift_last_success_timestamp_seconds", "Последний успешный анализ")
SAMPLES = Gauge("equipment_drift_window_samples", "Число наблюдений окна")
EVENTS = Gauge("equipment_journal_events", "Уникальные события журнала")
RECEIVED = Gauge("equipment_inbox_events", "Полученные n8n события")
ERRORS = Gauge("equipment_journal_errors", "Сохраненные ошибки")
FAILURES = Counter("equipment_monitor_errors_total", "Ошибки мониторинга")
FEATURE = Gauge("equipment_input_mean", "Среднее входного признака", ["feature"])
PROBABILITY = Gauge("equipment_window_failure_probability_mean", "Средняя вероятность отказа окна")


def check_once() -> dict[str, Any]:
    config = parameters()["monitoring"]
    with psycopg.connect(get_settings().database_url, row_factory=dict_row) as conn:
        rows = conn.execute(
            (
                "SELECT features,processed_at,failure_probability FROM predictions"
                " ORDER BY processed_at DESC,event_id DESC LIMIT %s"
            ),
            (config["window_size"],),
        ).fetchall()
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM predictions) events,(SELECT count(*)"
            " FROM event_inbox) received,(SELECT count(*) FROM "
            "processing_errors) errors"
        ).fetchone()
        assert counts is not None
        EVENTS.set(counts["events"])
        RECEIVED.set(counts["received"])
        ERRORS.set(counts["errors"])
        current = pd.DataFrame([row["features"] for row in rows])
        result = evaluate(
            pd.read_parquet("data/processed/reference.parquet"),
            current,
            config,
            Path("reports/drift"),
        )
        SAMPLES.set(len(rows))
        STATUS.set(int(result["status"] == "ok"))
        if result["status"] == "ok":
            DRIFT.set(int(result["drift_detected"]))
            SHARE.set(result["drift_share"])
            LAST.set(time.time())
            PROBABILITY.set(sum(r["failure_probability"] for r in rows) / len(rows))
            for name in NUMERIC_FEATURES:
                FEATURE.labels(name).set(float(current[name].mean()))
            for name, metric in result["features"].items():
                SCORE.labels(name).set(metric["score"])
                FLAG.labels(name).set(int(metric["drifted"]))
        else:
            # Missing data is unknown, never healthy. Dashboards gate on STATUS.
            DRIFT.set(float("nan"))
            SHARE.set(float("nan"))
        conn.execute(
            (
                "INSERT INTO drift_reports(status,window_start,window_end,sample_s"
                "ize,drift_detected,drift_share,results,html_path) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb,%s)"
            ),
            (
                result["status"],
                rows[-1]["processed_at"] if rows else None,
                rows[0]["processed_at"] if rows else None,
                len(rows),
                result.get("drift_detected"),
                result.get("drift_share"),
                json.dumps(result),
                result.get("html_path"),
            ),
        )
    return result


def main() -> None:
    configure_logging()
    start_http_server(get_settings().monitoring_port)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    while not stop.is_set():
        try:
            check_once()
        except Exception:
            FAILURES.inc()
            STATUS.set(0)
            DRIFT.set(float("nan"))
            SHARE.set(float("nan"))
            logging.exception("Ошибка анализа дрейфа")
        stop.wait(parameters()["monitoring"]["interval_seconds"])


if __name__ == "__main__":
    main()
