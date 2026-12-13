"""Shared strict event contract; all consumers use the same physical bounds."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

NUMERIC_FEATURES = [
    "air_temperature",
    "process_temperature",
    "rotational_speed",
    "torque",
    "tool_wear",
]
FEATURES = ["type", *NUMERIC_FEATURES]
FORBIDDEN_FEATURES = {"UDI", "Product ID", "Machine failure", "TWF", "HDF", "PWF", "OSF", "RNF"}
COLUMN_MAP = {
    "Type": "type",
    "Air temperature [K]": "air_temperature",
    "Process temperature [K]": "process_temperature",
    "Rotational speed [rpm]": "rotational_speed",
    "Torque [Nm]": "torque",
    "Tool wear [min]": "tool_wear",
    "Machine failure": "target",
}


class Features(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    type: Literal["L", "M", "H"]
    air_temperature: Annotated[float, Field(ge=250, le=350)]
    process_temperature: Annotated[float, Field(ge=250, le=400)]
    rotational_speed: Annotated[float, Field(ge=100, le=5000)]
    torque: Annotated[float, Field(ge=0, le=150)]
    tool_wear: Annotated[float, Field(ge=0, le=500)]

    @model_validator(mode="after")
    def validate_temperatures(self) -> "Features":
        if self.process_temperature < self.air_temperature:
            raise ValueError("Температура процесса ниже температуры воздуха")
        return self


class TelemetryEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    equipment_id: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    timestamp: datetime
    features: Features
    mode: Literal["normal", "drift", "recovery"] = "normal"

    @model_validator(mode="after")
    def validate_timestamp(self) -> "TelemetryEvent":
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("Необходим часовой пояс временной метки")
        return self


class Prediction(BaseModel):
    event_id: UUID
    equipment_id: str
    prediction: int = Field(ge=0, le=1)
    failure_probability: float = Field(ge=0, le=1)
    risk: Literal["normal", "warning", "critical"]
    model_version: str
    model_name: str
    threshold: float
    processed_at: datetime
    processing_ms: float = Field(ge=0)


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[TelemetryEvent] = Field(min_length=1, max_length=1000)


def classify_risk(probability: float, threshold: float) -> Literal["normal", "warning", "critical"]:
    if not 0 <= probability <= 1 or not 0 < threshold < 1:
        raise ValueError("Вероятность или порог вне допустимого диапазона")
    if probability >= max(threshold, 0.8):
        return "critical"
    return "warning" if probability >= threshold else "normal"
