"""A real Kafka -> n8n -> API -> PostgreSQL -> Evidently experiment."""

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row

from src.common.config import get_settings
from src.common.files import save_json


def wait_processed(ids: list[str], deadline_seconds: int = 240) -> None:
    deadline = time.monotonic() + deadline_seconds
    while time.monotonic() < deadline:
        with psycopg.connect(get_settings().database_url) as conn:
            row = conn.execute(
                "SELECT count(*) FROM predictions WHERE event_id=ANY(%s::uuid[])", (ids,)
            ).fetchone()
            assert row is not None
            count = row[0]
        if count == len(ids):
            return
        time.sleep(2)
    raise TimeoutError(f"Через n8n прошло {count}/{len(ids)} событий")


def main() -> None:
    from src.monitoring.main import check_once

    root = Path("artifacts/runtime/demo") / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    root.mkdir(parents=True, exist_ok=True)
    httpx.get("http://api:8000/ready", timeout=10).raise_for_status()
    results = []
    # One producer at a time: an unrelated stream would contaminate the sliding window.
    for i, mode in enumerate(["normal", "drift", "recovery"]):
        started = datetime.now(UTC).isoformat()
        manifest = root / f"{mode}-events.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "src.producer.main",
                "--mode",
                mode,
                "--count",
                "700",
                "--rate",
                "20",
                "--seed",
                str(42 + i),
                "--output",
                str(manifest),
            ],
            check=True,
        )
        sent = json.loads(manifest.read_text())
        wait_processed(sent["event_ids"])
        analysis = check_once()
        if analysis["status"] != "ok":
            raise AssertionError("Недостаточное окно для проверки")
        expected = mode == "drift"
        if analysis["drift_detected"] != expected:
            save_json(root / f"{mode}-unexpected.json", analysis)
            raise AssertionError(
                f"Статистический результат {mode} не подтвердил ожидаемый сценарий: {analysis}"
            )
        save_json(
            "artifacts/runtime/demo-current.json",
            {"mode": mode, "evidence_dir": str(root), "report": analysis["html_path"]},
        )
        # Poll real scrapes and alerts: a fixed sleep can miss the 30s pending period.
        observed_after = time.time()
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:

            def metric(expression: str) -> float | None:
                response = httpx.get(
                    "http://prometheus:9090/api/v1/query", params={"query": expression}, timeout=15
                )
                response.raise_for_status()
                values = response.json()["data"]["result"]
                return float(values[0]["value"][1]) if values else None

            last_check = metric("equipment_drift_last_success_timestamp_seconds")
            observed_drift = metric("equipment_dataset_drift")
            response = httpx.get("http://prometheus:9090/api/v1/alerts", timeout=15)
            response.raise_for_status()
            alerts = response.json()
            firing = [
                a
                for a in alerts["data"]["alerts"]
                if a["labels"]["alertname"] == "EquipmentDataDrift" and a["state"] == "firing"
            ]
            fresh = last_check is not None and last_check >= observed_after
            if fresh and observed_drift == int(expected) and bool(firing) == expected:
                break
            time.sleep(2)
        else:
            raise AssertionError("Prometheus не подтвердил свежую фазу и состояние alert")
        with psycopg.connect(get_settings().database_url, row_factory=dict_row) as conn:
            window = conn.execute(
                "SELECT min(processed_at) first,max(processed_at) last,count(*) "
                "total FROM (SELECT processed_at FROM predictions ORDER BY "
                "processed_at DESC,event_id DESC LIMIT 500) w"
            ).fetchone()
        assert window is not None
        result = {
            "mode": mode,
            "started_at": started,
            "ended_at": datetime.now(UTC).isoformat(),
            "delivered": sent["delivered"],
            "window": {k: str(v) for k, v in window.items()},
            "analysis": analysis,
            "alerts": alerts,
        }
        results.append(result)
        save_json(root / f"{mode}.json", result)
        save_json(
            "artifacts/runtime/demo-current.json",
            {"mode": mode, "evidence_dir": str(root), "report": analysis["html_path"]},
        )
    save_json(root / "result.json", {"status": "passed", "phases": results})
    save_json(
        "artifacts/runtime/demo-result.json",
        {"status": "passed", "evidence_dir": str(root), "phases": results},
    )


if __name__ == "__main__":
    main()
