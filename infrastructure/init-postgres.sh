#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres   -v app_password="$APP_PASSWORD" -v mlflow_password="$MLFLOW_PASSWORD"   -v n8n_password="$N8N_DB_PASSWORD" -v grafana_password="$GRAFANA_DB_PASSWORD" <<'SQL'
CREATE ROLE equipment LOGIN PASSWORD :'app_password';
CREATE ROLE mlflow LOGIN PASSWORD :'mlflow_password';
CREATE ROLE n8n LOGIN PASSWORD :'n8n_password';
CREATE ROLE grafana_reader LOGIN PASSWORD :'grafana_password';
CREATE DATABASE equipment OWNER equipment;
CREATE DATABASE mlflow OWNER mlflow;
CREATE DATABASE n8n OWNER n8n;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname equipment -f /migrations/001_monitoring.sql
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname equipment <<'SQL'
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO equipment;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO equipment;
GRANT CONNECT ON DATABASE equipment TO grafana_reader;
GRANT USAGE ON SCHEMA public TO grafana_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO grafana_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO grafana_reader;
SQL
