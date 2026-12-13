import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from src.api.model import RegistryModel
from src.common.config import get_settings
from src.common.logging import configure_logging
from src.common.schema import BatchRequest, Prediction, TelemetryEvent, classify_risk

REQUESTS = Counter("equipment_api_requests_total", "Входные запросы", ["route", "status"])
PREDICTIONS = Counter("equipment_predictions_total", "Прогнозы", ["risk"])
ERRORS = Counter("equipment_api_errors_total", "Ошибки", ["kind"])
LATENCY = Histogram(
    "equipment_api_duration_seconds",
    "Время ответа",
    ["route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
MODEL = Gauge("equipment_model_info", "Версия модели", ["version"])
READY = Gauge("equipment_model_ready", "Готовность модели")
PROBABILITY = Histogram(
    "equipment_failure_probability",
    "Вероятности отказа",
    buckets=(0, 0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 1),
)
logger = logging.getLogger(__name__)


def create_app(model: Any = None) -> FastAPI:
    registry = model or RegistryModel(get_settings())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging()

        async def load_loop() -> None:
            while registry.pipeline is None:
                try:
                    await asyncio.to_thread(registry.load)
                    READY.set(1)
                    MODEL.labels(registry.version).set(1)
                except Exception:
                    READY.set(0)
                    logger.exception("Ошибка загрузки из Model Registry")
                    await asyncio.sleep(10)

        task = asyncio.create_task(load_loop())
        yield
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    app = FastAPI(title="Предиктивный мониторинг оборудования", version="1.0.0", lifespan=lifespan)
    app.state.model = registry

    @app.middleware("http")
    async def measure(request: Request, call_next: Any) -> Response:
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            if path != "/metrics":
                REQUESTS.labels(path, str(status)).inc()
                LATENCY.labels(path).observe(time.perf_counter() - start)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> Response:
        from fastapi.exception_handlers import request_validation_exception_handler

        ERRORS.labels("validation").inc()
        return await request_validation_exception_handler(request, exc)

    @app.get("/health", summary="Проверка процесса")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", summary="Готовность модели")
    def ready() -> dict[str, str]:
        if registry.pipeline is None:
            raise HTTPException(503, "Модель еще не загружена из Model Registry")
        return {"status": "ready", "model_version": registry.version}

    @app.get("/model/info", summary="Зарегистрированная модель")
    def model_info() -> dict[str, Any]:
        ready()
        return {
            "name": get_settings().model_name,
            "version": registry.version,
            "alias": get_settings().model_alias,
            "threshold": registry.threshold,
            "source": "MLflow Model Registry",
        }

    def infer(events: list[TelemetryEvent]) -> list[Prediction]:
        ready()
        start = time.perf_counter()
        try:
            values = registry.probabilities([e.features.model_dump() for e in events])
            if len(values) != len(events):
                raise ValueError("Число прогнозов не соответствует событиям")
            duration = (time.perf_counter() - start) * 1000
            result = []
            for event, probability in zip(events, values, strict=True):
                risk = classify_risk(probability, registry.threshold)
                row = Prediction(
                    event_id=event.event_id,
                    equipment_id=event.equipment_id,
                    prediction=int(probability >= registry.threshold),
                    failure_probability=probability,
                    risk=risk,
                    model_version=registry.version,
                    model_name=get_settings().model_name,
                    threshold=registry.threshold,
                    processed_at=datetime.now(UTC),
                    processing_ms=duration,
                )
                PREDICTIONS.labels(risk).inc()
                PROBABILITY.observe(probability)
                result.append(row)
            logger.info(
                "Прогнозирование: batch_size=%s version=%s processing_ms=%.3f",
                len(events),
                registry.version,
                duration,
            )
            return result
        except Exception as error:
            ERRORS.labels("inference").inc()
            logger.exception("Ошибка прогнозирования")
            raise HTTPException(503, "Ошибка прогнозирования") from error

    @app.post("/predict", response_model=Prediction, summary="Прогноз одного события")
    def predict(event: TelemetryEvent) -> Prediction:
        return infer([event])[0]

    @app.post("/predict/batch", response_model=list[Prediction], summary="Пакетный прогноз")
    def batch(request: BatchRequest) -> list[Prediction]:
        return infer(request.events)

    @app.get("/metrics", summary="Метрики Prometheus")
    def prometheus() -> Response:
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    return app


app = create_app()
