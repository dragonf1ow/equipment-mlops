from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.files import save_json
from src.common.schema import FEATURES


def extract_drift(snapshot: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    columns = {}
    overall = None
    for metric in snapshot["metrics"]:
        config = metric.get("config", {})
        name = metric.get("metric_name", "")
        if "DriftedColumnsCount" in name:
            overall = float(metric["value"]["share"])
        if "ValueDrift" in name:
            column = config["column"]
            score = float(metric["value"])
            threshold = (
                settings["categorical_threshold"]
                if column == "type"
                else settings["numeric_threshold"]
            )
            columns[column] = {"score": score, "threshold": threshold, "drifted": score > threshold}
    if set(columns) != set(FEATURES) or overall is None:
        raise ValueError("Неожиданная схема результата Evidently; результат не публикуется")
    return {
        "drift_share": overall,
        "drift_detected": overall >= settings["drift_share"],
        "features": columns,
    }


def evaluate(
    reference: Any, current: Any, settings: dict[str, Any], output: Path
) -> dict[str, Any]:
    if len(current) < settings["min_samples"]:
        return {"status": "insufficient_data", "sample_size": len(current), "drift_detected": None}
    from evidently import Report
    from evidently.presets import DataDriftPreset

    report = Report(
        [
            DataDriftPreset(
                columns=FEATURES,
                num_method=settings["numeric_method"],
                cat_method=settings["categorical_method"],
                num_threshold=settings["numeric_threshold"],
                cat_threshold=settings["categorical_threshold"],
                drift_share=settings["drift_share"],
            )
        ]
    )
    snapshot = report.run(reference_data=reference[FEATURES], current_data=current[FEATURES])
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    html = output / f"{stamp}.html"
    snapshot.save_html(str(html))
    raw = snapshot.dict()
    save_json(output / f"{stamp}-raw.json", raw)
    result = {
        "status": "ok",
        "sample_size": len(current),
        "checked_at": datetime.now(UTC).isoformat(),
        "html_path": str(html),
        **extract_drift(raw, settings),
    }
    save_json(output / f"{stamp}.json", result)
    return result
