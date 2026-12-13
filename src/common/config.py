from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    mlflow_tracking_uri: str = "http://mlflow:5000"
    model_name: str = "equipment-failure"
    model_alias: str = "champion"
    database_url: str = ""
    kafka_bootstrap_servers: str = "kafka:9092"
    api_url: str = "http://api:8000"
    monitoring_port: int = 8001
    api_workers: int = 1
    shutdown_timeout_seconds: int = 30


@lru_cache
def get_settings() -> Settings:
    return Settings()
