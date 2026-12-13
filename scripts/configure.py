"""Generate private local credentials once. Existing secrets are never overwritten."""

import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def configure() -> None:
    env = ROOT / ".env"
    if env.exists():
        raise FileExistsError(".env уже существует; используйте имеющиеся секреты")
    keys = [
        "POSTGRES_PASSWORD",
        "APP_PASSWORD",
        "MLFLOW_PASSWORD",
        "N8N_DB_PASSWORD",
        "GRAFANA_DB_PASSWORD",
        "GRAFANA_ADMIN_PASSWORD",
        "N8N_ENCRYPTION_KEY",
    ]
    values = {key: secrets.token_hex(24) for key in keys}
    text = (ROOT / ".env.example").read_text()
    for key, value in values.items():
        text = text.replace(f"{key}=CHANGE_ME", f"{key}={value}")
    text = text.replace("equipment:CHANGE_ME@", f"equipment:{values['APP_PASSWORD']}@")
    descriptor = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(text)
    folder = ROOT / ".secrets"
    folder.mkdir(mode=0o700, exist_ok=True)
    print("Созданы .env и закрытый каталог .secrets")


if __name__ == "__main__":
    configure()
