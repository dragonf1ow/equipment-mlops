from typing import Any

from src.common.config import Settings


class RegistryModel:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.pipeline: Any = None
        self.version = ""
        self.threshold = 0.5

    def load(self) -> None:
        import mlflow
        import mlflow.sklearn

        mlflow.set_tracking_uri(self.settings.mlflow_tracking_uri)
        client = mlflow.MlflowClient()
        version = client.get_model_version_by_alias(
            self.settings.model_name, self.settings.model_alias
        )
        threshold = float(version.tags["decision_threshold"])
        if not 0 < threshold < 1:
            raise ValueError("Порог модели вне допустимого диапазона")
        pipeline = mlflow.sklearn.load_model(
            f"models:/{self.settings.model_name}/{version.version}"
        )
        self.pipeline, self.version, self.threshold = pipeline, str(version.version), threshold

    def probabilities(self, rows: list[dict[str, Any]]) -> list[float]:
        if self.pipeline is None:
            raise RuntimeError("Модель недоступна")
        import pandas as pd

        from src.common.schema import FEATURES

        return self.pipeline.predict_proba(pd.DataFrame(rows)[FEATURES])[:, 1].tolist()
