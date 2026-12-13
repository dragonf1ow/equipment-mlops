# Предиктивный мониторинг промышленного оборудования

Авторы: **Могильников И.Д.**, **Могильникова С.Р.**

Телеметрия проходит через Kafka и n8n в FastAPI. API загружает модель
из MLflow Model Registry. n8n записывает прогнозы в PostgreSQL и публикует
их в Kafka. Evidently отслеживает дрейф, Prometheus собирает метрики,
Grafana показывает прогнозы и состояние сервисов.

## Запуск

Нужны Linux или WSL2, работающий Docker Engine с Docker Compose (проверена
версия 2.37.1), Git, Make, Python 3 и curl. Для первой сборки требуется
доступ к реестрам образов, PyPI и источнику датасета UCI. Ориентир для
локального стенда — 4 ядра, 12 ГиБ ОЗУ и 15 ГиБ на диске.

```bash
git clone https://github.com/dragonf1ow/equipment-mlops.git
cd equipment-mlops
make bootstrap
```

Для rootless Docker перед запуском укажи сокет своего демона и используй
дополнительную конфигурацию Compose.

```bash
export DOCKER_HOST="unix://${XDG_RUNTIME_DIR}/docker.sock"
export COMPOSE_FILE="compose.yaml:infrastructure/compose.rootless.yaml"
make bootstrap
```

`bootstrap` создаёт локальные секреты, собирает образ, запускает
PostgreSQL, Kafka и MLflow, загружает и проверяет датасет, запускает
DVC-конвейер и регистрирует модель. После этого запускаются API, n8n и
мониторинг. Оба процесса n8n импортируются и публикуются автоматически.
Первый запуск без восстановленной модели обучает три алгоритма и
занимает несколько минут. Повторный запуск переиспользует актуальные
артефакты DVC.

| Интерфейс | Адрес | Учётные данные |
|---|---|---|
| FastAPI / Swagger | http://localhost:8000/docs | Локальный доступ |
| MLflow | http://localhost:5000 | Локальный доступ |
| n8n | http://localhost:5678 | Владелец и пароль в `.secrets/local-owner.json` |
| Grafana | http://localhost:3000/d/equipment-monitoring | Логин `admin`, пароль `GRAFANA_ADMIN_PASSWORD` из `.env` |
| Prometheus | http://localhost:9090 | Локальный доступ |

## Проверка запуска

```bash
docker compose ps
curl -fsS http://localhost:8000/ready
curl -fsS http://localhost:8000/model/info
make producer MODE=normal RATE=10 COUNT=100
```

В n8n открой **Overview → Workflows → Обработка промышленной телеметрии
→ Executions** и проверь свежие выполнения. В Grafana выбери интервал
**Last 15 minutes** и проверь счётчики событий. Чтобы проверить дрейф,
запусти `make demo` отдельно от другого потока телеметрии. Эта команда
последовательно отправляет нормальные данные, данные с изменённым
распределением и данные восстановления. Отчёты Evidently появляются
локально в `reports/drift/`.

| Команда | Назначение |
|---|---|
| `make preflight` | Проверить Docker, Compose и доступ к сети |
| `make up` | Запустить ранее инициализированный стенд |
| `make down` | Остановить сервисы, сохранив данные в volumes |
| `make logs` | Смотреть журналы контейнеров |
| `make prepare` / `make train` | Выполнить стадии DVC |
| `make register` | Зарегистрировать локальный Pipeline в MLflow |
| `make switch VERSION=1` | Назначить версию модели и перезапустить API |
| `make restore` | Проверить восстановление из локального DVC remote |

## DVC

Версионируются исходные и обработанные данные, обученный Pipeline и
`reports/training/champion.json`. Реестр моделей использует этот JSON,
чтобы восстановить параметры выбранной версии, порог классификации
и метрики. Обучение использует открытый [AI4I 2020, UCI](https://archive.ics.uci.edu/dataset/601/ai4i)
(CC BY 4.0). Конфигурация DVC и контрольные суммы хранятся в Git.
Локальное хранилище `storage/dvc-remote/` создаётся при первом запуске.
Если оно уже заполнено, выполни `dvc pull -r local` перед `make bootstrap`,
чтобы запустить стенд с сохранённой моделью.

Если нужно передать готовую модель через Yandex Object Storage, подготовь
бакет и установи DVC 3.59.2 с расширением S3 в отдельное окружение с Python
3.12. Команды выполняй из корня проекта после `make bootstrap`.

```bash
python3.12 -m venv .venv-dvc
source .venv-dvc/bin/activate
python -m pip install 'dvc[s3]==3.59.2'
aws configure --profile equipment-dvc
dvc remote add cloud s3://BUCKET/equipment-mlops-runtime
dvc remote modify cloud endpointurl https://storage.yandexcloud.net
dvc remote modify cloud region ru-central1
dvc remote modify --local cloud profile equipment-dvc
dvc push -r cloud
dvc status -c -r cloud
```

Подставь имя бакета вместо `BUCKET`. Закоммить `.dvc/config` и
`dvc.lock`, если он изменился при обучении. По этим файлам получатель
найдёт адрес хранилища и нужные версии данных и модели. Получатель настраивает
свой AWS-профиль с правом чтения и после активации своего окружения DVC
выполняет `dvc remote modify --local cloud profile equipment-dvc`,
`dvc pull -r cloud` и `make bootstrap`. Секреты остаются в локальных
настройках. Используй новый префикс `equipment-mlops-runtime`, чтобы
отделить эти объекты от предыдущих выгрузок.

## Структура

- `src/` — подготовка данных, обучение, API, генератор и мониторинг.
- `infrastructure/`, `migrations/`, `dashboards/` — развёртывание, PostgreSQL и мониторинг.
- `workflows/` — процессы n8n и их исходные JS/SQL-компоненты.
- `scripts/` — запуск и управление стендом, регенерация процессов n8n и проверка DVC.
- `artifacts/` и `reports/` создаются локально при запуске. Они содержат
  журналы, технические отчёты и результаты проверок.
