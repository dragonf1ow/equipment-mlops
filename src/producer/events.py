import random
from datetime import UTC, datetime
from typing import Any, Literal, cast
from uuid import uuid4

from src.common.schema import Features, TelemetryEvent


def transform(features: dict[str, Any], mode: str, rng: random.Random) -> dict[str, Any]:
    if mode not in {"normal", "drift", "recovery"}:
        raise ValueError("Неизвестный режим генератора")
    result = features.copy()
    if mode == "drift":
        # A hotter, more heavily loaded operating regime; labels are never fabricated.
        rise = rng.uniform(5, 8)
        result["air_temperature"] = min(345, result["air_temperature"] + rise)
        result["process_temperature"] = min(395, result["process_temperature"] + rise + 2)
        result["torque"] = min(145, result["torque"] * 1.35)
        result["rotational_speed"] = max(100, result["rotational_speed"] * 0.85)
    Features.model_validate(result)
    return result


def create_event(row: dict[str, Any], mode: str, rng: random.Random) -> TelemetryEvent:
    return TelemetryEvent(
        event_id=uuid4(),
        equipment_id=f"equipment-{rng.randrange(1, 21):03}",
        timestamp=datetime.now(UTC),
        features=Features(**transform(row, mode, rng)),
        mode=cast(Literal["normal", "drift", "recovery"], mode),
    )
