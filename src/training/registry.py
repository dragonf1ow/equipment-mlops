import argparse
import json
from pathlib import Path
from typing import Any

import mlflow
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from src.common.config import get_settings
from src.common.files import digest, save_json
from src.common.schema import FEATURES


def recover_run(client: MlflowClient, champion: dict[str, Any]) -> str:
    """Restore a DVC model into an empty registry without silently retraining it."""
    try:
        client.get_run(champion["run_id"])
        return str(champion["run_id"])
    except MlflowException as error:
        if error.error_code != "RESOURCE_DOES_NOT_EXIST":
            raise
    import mlflow.sklearn
    import pandas as pd
    from mlflow.models import infer_signature

    pipeline = mlflow.sklearn.load_model("models/champion")
    example = pd.read_parquet("data/processed/train.parquet")[FEATURES].head(3)
    mlflow.set_experiment("Предиктивный мониторинг оборудования")
    with mlflow.start_run(run_name="DVC recovery") as run:
        mlflow.set_tags(
            {
                "source_run_id": champion["run_id"],
                "evaluation_origin": "historic DVC artifact, not new evaluation",
                "authors": "Могильников И.Д.; Могильникова С.Р.",
            }
        )
        mlflow.log_params(
            {
                "algorithm": champion["algorithm"],
                "threshold": champion["threshold"],
                "data_sha256": digest(Path("data/raw/ai4i2020.csv")),
                **pipeline.named_steps["classifier"].get_params(),
            }
        )
        mlflow.log_metrics(
            {
                "historic_cv_pr_auc": champion["cv_pr_auc"],
                **{f"historic_test_{k}": v for k, v in champion["test"].items()},
            }
        )
        mlflow.log_artifact("reports/training/champion.json")
        mlflow.sklearn.log_model(
            pipeline,
            "pipeline",
            input_example=example,
            signature=infer_signature(example, pipeline.predict(example)),
        )
        return str(run.info.run_id)


def register() -> str:
    settings = get_settings()
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    client = MlflowClient()
    champion = json.loads(Path("reports/training/champion.json").read_text())
    existing = [
        v
        for v in client.search_model_versions(f"name = {settings.model_name!r}")
        if v.run_id == champion["run_id"] or v.tags.get("source_run_id") == champion["run_id"]
    ]
    if existing:
        version = existing[0]
    else:
        run_id = recover_run(client, champion)
        version = mlflow.register_model(
            f"runs:/{run_id}/pipeline", settings.model_name, await_registration_for=120
        )
    client.set_model_version_tag(
        settings.model_name, version.version, "source_run_id", champion["run_id"]
    )
    client.set_model_version_tag(
        settings.model_name, version.version, "decision_threshold", str(champion["threshold"])
    )
    for key, value in champion["test"].items():
        client.set_model_version_tag(
            settings.model_name, version.version, f"test_{key}", str(value)
        )
    client.set_registered_model_alias(settings.model_name, settings.model_alias, version.version)
    save_json(
        "artifacts/runtime/registry.json",
        {
            "name": settings.model_name,
            "version": version.version,
            "alias": settings.model_alias,
            "run_id": version.run_id,
            "source_run_id": champion["run_id"],
        },
    )
    return str(version.version)


def switch(version: str) -> None:
    settings = get_settings()
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    client = MlflowClient()
    target = client.get_model_version(settings.model_name, version)
    if "decision_threshold" not in target.tags:
        raise ValueError("У выбранной версии отсутствует проверенный порог")
    # API pins the numeric version at startup; deploy/restart is a separate controlled step.
    client.set_registered_model_alias(settings.model_name, settings.model_alias, version)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--switch")
    args = parser.parse_args()
    switch(args.switch) if args.switch else register()
