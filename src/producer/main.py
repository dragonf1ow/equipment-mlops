import argparse
import logging
import random
import signal
import threading
import time
from typing import Any

from src.common.config import get_settings
from src.common.files import save_json
from src.common.logging import configure_logging
from src.common.schema import FEATURES
from src.producer.events import create_event

logger = logging.getLogger(__name__)


def run(mode: str, count: int, rate: float, seed: int, output: str | None = None) -> None:
    if rate <= 0 or count < 0:
        raise ValueError("Частота должна быть положительной, число событий неотрицательным")
    import pandas as pd
    from confluent_kafka import Producer
    from prometheus_client import Counter, start_http_server

    sent = Counter("equipment_telemetry_sent_total", "Подтвержденные брокером события", ["mode"])
    errors = Counter("equipment_telemetry_errors_total", "Ошибки доставки")
    start_http_server(8002)
    producer = Producer(
        {
            "bootstrap.servers": get_settings().kafka_bootstrap_servers,
            "enable.idempotence": True,
            "acks": "all",
            "retries": 10,
            "delivery.timeout.ms": 120000,
            "client.id": "equipment-producer",
        }
    )
    rows = pd.read_parquet("data/processed/train.parquet")[FEATURES].to_dict("records")
    rng = random.Random(seed)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    delivered: list[str] = []
    failures: list[str] = []
    delivered_count = 0

    def delivered_callback(error: Any, message: Any) -> None:
        nonlocal delivered_count
        if error:
            errors.inc()
            failures.append(str(error))
            logger.error("Ошибка доставки: %s", error)
        else:
            sent.labels(mode).inc()
            delivered_count += 1
            if output:
                delivered.append(message.key().decode())

    index = 0
    try:
        while not stop.is_set() and (count == 0 or index < count):
            start = time.perf_counter()
            event = create_event(rng.choice(rows), mode, rng)
            while not stop.is_set():
                try:
                    producer.produce(
                        "equipment.telemetry",
                        key=str(event.event_id),
                        value=event.model_dump_json(),
                        on_delivery=delivered_callback,
                    )
                    break
                except BufferError:
                    producer.poll(0.5)
            producer.poll(0)
            index += 1
            stop.wait(max(0, 1 / rate - (time.perf_counter() - start)))
    finally:
        remaining = producer.flush(30)
        if output:
            save_json(
                output,
                {
                    "mode": mode,
                    "seed": seed,
                    "requested": count,
                    "delivered": delivered_count,
                    "event_ids": delivered,
                    "errors": failures,
                    "remaining": remaining,
                },
            )
        if failures or remaining:
            raise RuntimeError(f"Не доставлено: {remaining}; ошибки: {failures}")


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["normal", "drift", "recovery"], default="normal")
    parser.add_argument("--count", type=int, default=0)
    parser.add_argument("--rate", type=float, default=5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output")
    args = parser.parse_args()
    run(args.mode, args.count, args.rate, args.seed, args.output)
