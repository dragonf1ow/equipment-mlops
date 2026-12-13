import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from sklearn.model_selection import train_test_split

from src.common.files import digest, parameters, save_json
from src.common.schema import COLUMN_MAP, FEATURES, NUMERIC_FEATURES, Features


def validate_raw(frame: pd.DataFrame) -> pd.DataFrame:
    required = set(COLUMN_MAP) | {"UDI", "Product ID", "TWF", "HDF", "PWF", "OSF", "RNF"}
    if set(frame.columns) != required:
        raise ValueError(f"Неожиданная схема: {set(frame.columns) ^ required}")
    if frame["UDI"].duplicated().any():
        raise ValueError("Повторяющийся идентификатор наблюдения")
    result = frame.rename(columns=COLUMN_MAP)
    if not set(result["target"].unique()) <= {0, 1}:
        raise ValueError("Некорректная целевая переменная")
    for column in NUMERIC_FEATURES:
        result[column] = pd.to_numeric(result[column], errors="raise")
    for row in result[FEATURES].dropna().to_dict("records"):
        Features.model_validate(row)
    return result


def prepare() -> None:
    params = parameters()
    source = Path("data/raw/ai4i2020.csv")
    manifest = json.loads(Path(params["data"]["manifest"]).read_text())
    if digest(source) != manifest["csv_sha256"]:
        raise ValueError("Данные не соответствуют manifest")
    raw = pd.read_csv(source)
    if len(raw) != manifest["expected_rows"]:
        raise ValueError("Неожиданное число строк")
    frame = validate_raw(raw)
    # Identical feature rows stay in one split to prevent train/test contamination.
    frame = frame.drop_duplicates(subset=FEATURES + ["target"])
    ambiguous = frame.duplicated(subset=FEATURES, keep=False)
    if ambiguous.any():
        raise ValueError("Одинаковые признаки имеют разные метки; требуется анализ источника")
    selected = frame[FEATURES + ["target"]]
    trainval, test = train_test_split(
        selected,
        test_size=params["data"]["test_fraction"],
        random_state=params["seed"],
        stratify=selected.target,
    )
    val_fraction = params["data"]["validation_fraction"] / (1 - params["data"]["test_fraction"])
    train, validation = train_test_split(
        trainval, test_size=val_fraction, random_state=params["seed"], stratify=trainval.target
    )
    out = Path("data/processed")
    out.mkdir(parents=True, exist_ok=True)
    for name, split in [("train", train), ("validation", validation), ("test", test)]:
        split.to_parquet(out / f"{name}.parquet", index=False)
    train[FEATURES].sample(n=min(2000, len(train)), random_state=params["seed"]).to_parquet(
        out / "reference.parquet", index=False
    )
    eda = Path("reports/eda")
    eda.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "rows": len(raw),
        "duplicates_removed": len(raw) - len(frame),
        "missing": raw.isna().sum().to_dict(),
        "types": raw.dtypes.astype(str).to_dict(),
        "class_counts": selected.target.value_counts().to_dict(),
        "splits": {
            k: len(v) for k, v in [("train", train), ("validation", validation), ("test", test)]
        },
        "outliers_iqr": {},
    }
    for column in NUMERIC_FEATURES:
        q1, q3 = train[column].quantile([0.25, 0.75])
        iqr = q3 - q1
        summary["outliers_iqr"][column] = int(
            ((train[column] < q1 - 1.5 * iqr) | (train[column] > q3 + 1.5 * iqr)).sum()
        )
    save_json(eda / "summary.json", summary)
    selected.describe(include="all").to_csv(eda / "description.csv")
    selected[NUMERIC_FEATURES].hist(figsize=(12, 8), bins=35)
    plt.tight_layout()
    plt.savefig(eda / "distributions.png")
    plt.close("all")
    # Physically valid extremes are retained: rare faults can be informative.


if __name__ == "__main__":
    prepare()
