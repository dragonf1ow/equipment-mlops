"""Select by CV PR-AUC, tune decision threshold on validation, test once frozen."""

import subprocess
import time
from importlib.metadata import distributions
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import mlflow
import mlflow.sklearn
import numpy as np
import pandas as pd
from mlflow.models import infer_signature
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    ConfusionMatrixDisplay,
    PrecisionRecallDisplay,
    RocCurveDisplay,
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    fbeta_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import GridSearchCV, StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src.common.config import get_settings
from src.common.files import digest, parameters, save_json
from src.common.schema import FEATURES, NUMERIC_FEATURES


def build_pipeline(algorithm: str, seed: int) -> Pipeline:
    numeric = Pipeline([("imputer", SimpleImputer(strategy="median")), ("scale", StandardScaler())])
    categorical = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("encode", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]
    )
    prep = ColumnTransformer(
        [("numeric", numeric, NUMERIC_FEATURES), ("type", categorical, ["type"])]
    )
    models = {
        "logistic": LogisticRegression(class_weight="balanced", max_iter=2000, random_state=seed),
        "forest": RandomForestClassifier(class_weight="balanced", random_state=seed, n_jobs=2),
        "boosting": HistGradientBoostingClassifier(class_weight="balanced", random_state=seed),
    }
    return Pipeline([("preprocessor", prep), ("classifier", models[algorithm])])


def metrics(y: pd.Series, probability: np.ndarray, threshold: float) -> dict[str, float]:
    predicted = (probability >= threshold).astype(int)
    return {
        "accuracy": float(accuracy_score(y, predicted)),
        "precision": float(precision_score(y, predicted, zero_division=0)),
        "recall": float(recall_score(y, predicted, zero_division=0)),
        "f1": float(f1_score(y, predicted, zero_division=0)),
        "roc_auc": float(roc_auc_score(y, probability)),
        "pr_auc": float(average_precision_score(y, probability)),
    }


def choose_threshold(y: pd.Series, probability: np.ndarray) -> float:
    candidates = np.unique(np.clip(probability, 0.001, 0.999))
    return float(
        max(
            candidates,
            key=lambda t: (fbeta_score(y, probability >= t, beta=2, zero_division=0), -t),
        )
    )


def train() -> None:
    settings, params = get_settings(), parameters()
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment("Предиктивный мониторинг оборудования")
    train_data, validation, test = [
        pd.read_parquet(f"data/processed/{s}.parquet") for s in ("train", "validation", "test")
    ]
    cv = StratifiedKFold(
        n_splits=params["training"]["cv_folds"], shuffle=True, random_state=params["seed"]
    )
    root = Path("reports/training")
    root.mkdir(parents=True, exist_ok=True)
    versions = sorted(
        f"{package.metadata['Name']}=={package.version}" for package in distributions()
    )
    (root / "dependencies.txt").write_text("\n".join(versions) + "\n")
    git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
    candidates: list[dict[str, Any]] = []
    for name, grid in params["training"]["models"].items():
        start = time.perf_counter()
        search = GridSearchCV(
            build_pipeline(name, params["seed"]),
            grid,
            scoring="average_precision",
            cv=cv,
            n_jobs=1,
            refit=True,
            error_score="raise",
            return_train_score=True,
        )
        search.fit(train_data[FEATURES], train_data.target)
        fit_seconds = time.perf_counter() - start
        probability = search.best_estimator_.predict_proba(validation[FEATURES])[:, 1]
        threshold = choose_threshold(validation.target, probability)
        result = metrics(validation.target, probability, threshold)
        folder = root / name
        folder.mkdir(exist_ok=True)
        pd.DataFrame(search.cv_results_).to_csv(folder / "cv_results.csv", index=False)
        matrix = confusion_matrix(validation.target, probability >= threshold)
        save_json(folder / "confusion_matrix.json", matrix.tolist())
        errors = validation.copy()
        errors["probability"] = probability
        errors["prediction"] = (probability >= threshold).astype(int)
        errors[errors.prediction != errors.target].to_csv(folder / "errors.csv", index=False)
        for label in ("confusion", "pr", "roc"):
            if label == "confusion":
                ConfusionMatrixDisplay(matrix).plot()
            elif label == "pr":
                PrecisionRecallDisplay.from_predictions(validation.target, probability)
            else:
                RocCurveDisplay.from_predictions(validation.target, probability)
            plt.savefig(folder / f"{label}.png", bbox_inches="tight")
            plt.close("all")
        duration = time.perf_counter() - start
        with mlflow.start_run(run_name=name) as run:
            mlflow.log_params(
                {
                    "algorithm": name,
                    "seed": params["seed"],
                    "threshold": threshold,
                    "data_sha256": digest(Path("data/raw/ai4i2020.csv")),
                    **search.best_params_,
                }
            )
            mlflow.set_tags(
                {
                    "git_commit": git.stdout.strip() if git.returncode == 0 else "uncommitted",
                    "selection_metric": "cv_average_precision",
                    "authors": "Могильников И.Д.; Могильникова С.Р.",
                }
            )
            mlflow.log_metrics(
                {
                    "cv_pr_auc": search.best_score_,
                    "training_seconds": fit_seconds,
                    "experiment_seconds": duration,
                    **{f"validation_{k}": v for k, v in result.items()},
                }
            )
            mlflow.log_artifacts(str(folder), artifact_path="evaluation")
            mlflow.log_artifact(str(root / "dependencies.txt"))
            mlflow.sklearn.log_model(
                search.best_estimator_,
                "pipeline",
                signature=infer_signature(
                    train_data[FEATURES], search.best_estimator_.predict(train_data[FEATURES])
                ),
                input_example=train_data[FEATURES].head(3),
            )
            candidates.append(
                {
                    "algorithm": name,
                    "cv_pr_auc": search.best_score_,
                    "validation": result,
                    "threshold": threshold,
                    "run_id": run.info.run_id,
                    "pipeline": search.best_estimator_,
                }
            )
    champion = max(candidates, key=lambda x: x["cv_pr_auc"])
    pipeline = champion.pop("pipeline")
    test_probability = pipeline.predict_proba(test[FEATURES])[:, 1]
    test_metrics = metrics(test.target, test_probability, champion["threshold"])
    with mlflow.start_run(run_id=champion["run_id"]):
        mlflow.log_metrics({f"test_{k}": v for k, v in test_metrics.items()})
        save_json(
            root / "test_confusion_matrix.json",
            confusion_matrix(test.target, test_probability >= champion["threshold"]).tolist(),
        )
        mlflow.log_artifact(str(root / "test_confusion_matrix.json"))
    model_dir = Path("models/champion")
    if model_dir.exists():
        import shutil

        shutil.rmtree(model_dir)
    mlflow.sklearn.save_model(
        pipeline,
        str(model_dir),
        input_example=train_data[FEATURES].head(3),
        signature=infer_signature(train_data[FEATURES], pipeline.predict(train_data[FEATURES])),
    )
    comparison = [{k: v for k, v in c.items() if k != "pipeline"} for c in candidates]
    save_json(root / "comparison.json", comparison)
    save_json(
        root / "champion.json",
        {
            **champion,
            "test": test_metrics,
            "model_name": settings.model_name,
            "selection_policy": (
                "Maximum five-fold CV average precision; F2 threshold on validation only"
            ),
        },
    )
    from src.training.registry import register

    register()


if __name__ == "__main__":
    train()
