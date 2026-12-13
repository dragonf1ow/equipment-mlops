"""Build n8n-native workflows; Python never consumes the telemetry topic."""

import json
from itertools import pairwise
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parents[1]
KAFKA = {"kafka": {"id": "equipmentKafka", "name": "Kafka оборудования"}}
POSTGRES = {"postgres": {"id": "equipmentPostgres", "name": "Журнал оборудования"}}


def node(
    name: str,
    kind: str,
    parameters: dict[str, Any],
    x: int,
    y: int = 0,
    version: float = 1,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "id": str(uuid5(NAMESPACE_URL, name)),
        "name": name,
        "type": "n8n-nodes-base." + kind,
        "typeVersion": version,
        "position": [x, y],
        "parameters": parameters,
        **extra,
    }


def pg(name: str, sql: str, params: str, x: int, y: int = 0) -> dict[str, Any]:
    return node(
        name,
        "postgres",
        {"operation": "executeQuery", "query": sql, "options": {"queryReplacement": params}},
        x,
        y,
        2.6,
        credentials=POSTGRES,
        retryOnFail=True,
        maxTries=3,
        waitBetweenTries=2000,
    )


def connect(connections: dict[str, Any], source: str, target: str, output: int = 0) -> None:
    main = connections.setdefault(source, {"main": []})["main"]
    while len(main) <= output:
        main.append([])
    main[output].append({"node": target, "type": "main", "index": 0})


def save(name: str, ident: str, nodes: list[dict[str, Any]], connections: dict[str, Any]) -> None:
    data = {
        "id": ident,
        "name": name,
        "active": False,
        "nodes": nodes,
        "connections": connections,
        "settings": {
            "executionOrder": "v1",
            "saveDataSuccessExecution": "all",
            "saveDataErrorExecution": "all",
            "executionTimeout": 120,
        },
        "versionId": str(uuid5(NAMESPACE_URL, name)),
        "meta": {"authors": "Могильников И.Д.; Могильникова С.Р."},
    }
    (ROOT / "workflows" / (ident + ".json")).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )


def leased_messages(name: str, x: int) -> dict[str, Any]:
    # The Postgres node emits a synthetic success item when RETURNING has no rows.
    return node(
        name,
        "code",
        {
            "jsCode": "return $input.all().filter(({json}) => "
            '["equipment.predictions", "equipment.errors"].includes(json.topic) '
            '&& typeof json.id === "string" && json.payload);'
        },
        x,
        version=2,
    )


def main() -> None:
    nodes = [
        node(
            "Телеметрия Kafka",
            "kafkaTrigger",
            {
                "topic": "equipment.telemetry",
                "groupId": "equipment-n8n-v1",
                "resolveOffset": "onSuccess",
                "options": {
                    "jsonParseMessage": False,
                    "fromBeginning": True,
                    "autoCommitThreshold": 1,
                    "batchSize": 1,
                },
            },
            0,
            version=1.3,
            credentials=KAFKA,
        ),
        node(
            "Конверт события",
            "code",
            {"jsCode": (ROOT / "workflows/normalize.js").read_text()},
            200,
            version=2,
        ),
        pg(
            "Надежный входящий журнал",
            (
                "INSERT INTO event_inbox(id,payload) VALUES($1,$2::jsonb) ON "
                "CONFLICT(id) DO UPDATE SET "
                "attempts=event_inbox.attempts+1,updated_at=now() RETURNING *;"
            ),
            "={{ [$json.id, JSON.stringify($json.payload)] }}",
            400,
        ),
        node(
            "Проверка события",
            "code",
            {"jsCode": (ROOT / "workflows/validate.js").read_text()},
            600,
            version=2,
        ),
        node(
            "Данные корректны",
            "if",
            {
                "conditions": {
                    "options": {"caseSensitive": True, "typeValidation": "strict", "version": 2},
                    "conditions": [
                        {
                            "id": "valid",
                            "leftValue": "={{ $json.valid }}",
                            "rightValue": True,
                            "operator": {
                                "type": "boolean",
                                "operation": "true",
                                "singleValue": True,
                            },
                        }
                    ],
                    "combinator": "and",
                },
                "options": {},
            },
            800,
            version=2.2,
        ),
        node(
            "Прогноз FastAPI",
            "httpRequest",
            {
                "method": "POST",
                "url": "http://api:8000/predict",
                "sendBody": True,
                "specifyBody": "json",
                "jsonBody": "={{ JSON.stringify($json.event) }}",
                "options": {"timeout": 30000},
            },
            1000,
            version=4.2,
            retryOnFail=True,
            maxTries=3,
            waitBetweenTries=2000,
            onError="continueErrorOutput",
        ),
        pg(
            "Транзакция прогноза",
            (ROOT / "workflows/store_prediction.sql").read_text(),
            (
                '={{ [JSON.stringify($("Проверка события").item.json.event), '
                'JSON.stringify($json), $("Проверка '
                'события").item.json.received_at, $execution.id] }}'
            ),
            1200,
        ),
        node(
            "Конверт ошибки",
            "code",
            {
                "jsCode": (
                    'const src = $("Проверка события").item.json; return '
                    "[{json:{id:src.id,event_id:src.event.event_id ?? "
                    "null,payload:src.event,error:$json.error ?? "
                    "src.validation_errors,execution_id:$execution.id}}];"
                )
            },
            1000,
            300,
            2,
        ),
        pg(
            "Транзакция ошибки",
            (ROOT / "workflows/store_error.sql").read_text(),
            (
                "={{ [$json.id,$json.event_id,JSON.stringify($json.payload),JSON.s"
                "tringify($json.error),$json.execution_id] }}"
            ),
            1200,
            300,
        ),
        pg(
            "Аренда сообщения",
            (
                "UPDATE outbox SET lease_until=now()+interval '60 "
                "seconds',lease_token=$2,attempts=attempts+1 WHERE id=$1 AND "
                "published_at IS NULL AND (lease_until IS NULL OR "
                "lease_until<now()) RETURNING *;"
            ),
            "={{ [$json.id,$execution.id] }}",
            1400,
        ),
        leased_messages("Только арендованные сообщения", 1550),
        node(
            "Публикация Kafka",
            "kafka",
            {
                "topic": "={{ $json.topic }}",
                "sendInputData": False,
                "message": "={{ JSON.stringify($json.payload) }}",
                "useKey": True,
                "key": "={{ $json.id }}",
                "options": {"acks": True},
            },
            1600,
            credentials=KAFKA,
            retryOnFail=True,
            maxTries=3,
            waitBetweenTries=2000,
        ),
        pg(
            "Подтверждение публикации",
            (
                "UPDATE outbox SET published_at=now(),lease_until=NULL WHERE id=$1"
                " AND lease_token=$2 RETURNING id;"
            ),
            '={{ [$("Аренда сообщения").item.json.id,$execution.id] }}',
            1800,
        ),
    ]
    links: dict[str, Any] = {}
    chain = [
        "Телеметрия Kafka",
        "Конверт события",
        "Надежный входящий журнал",
        "Проверка события",
        "Данные корректны",
        "Прогноз FastAPI",
        "Транзакция прогноза",
        "Аренда сообщения",
        "Только арендованные сообщения",
        "Публикация Kafka",
        "Подтверждение публикации",
    ]
    for a, b in pairwise(chain):
        connect(links, a, b)
    connect(links, "Данные корректны", "Конверт ошибки", 1)
    connect(links, "Прогноз FastAPI", "Конверт ошибки", 1)
    connect(links, "Конверт ошибки", "Транзакция ошибки")
    connect(links, "Транзакция ошибки", "Аренда сообщения")
    save("Обработка промышленной телеметрии", "equipment-main", nodes, links)
    claim = (
        "WITH selected AS (SELECT id FROM outbox WHERE published_at IS "
        "NULL AND (lease_until IS NULL OR lease_until<now()) ORDER BY "
        "created_at LIMIT 50 FOR UPDATE SKIP LOCKED) UPDATE outbox o SET "
        "lease_until=now()+interval '60 "
        "seconds',lease_token=$1,attempts=attempts+1 FROM selected s WHERE"
        " o.id=s.id RETURNING o.*;"
    )
    nodes = [
        node(
            "Повтор доставки",
            "scheduleTrigger",
            {"rule": {"interval": [{"field": "seconds", "secondsInterval": 10}]}},
            0,
            version=1.2,
        ),
        pg("Аренда outbox", claim, "={{ [$execution.id] }}", 250),
        leased_messages("Только записи outbox", 375),
        node(
            "По одному сообщению", "splitInBatches", {"batchSize": 1, "options": {}}, 400, version=3
        ),
        node(
            "Доставка Kafka",
            "kafka",
            {
                "topic": "={{ $json.topic }}",
                "sendInputData": False,
                "message": "={{ JSON.stringify($json.payload) }}",
                "useKey": True,
                "key": "={{ $json.id }}",
                "options": {"acks": True},
            },
            500,
            credentials=KAFKA,
            retryOnFail=True,
            maxTries=3,
            waitBetweenTries=2000,
        ),
        pg(
            "Подтверждение outbox",
            (
                "UPDATE outbox SET published_at=now(),lease_until=NULL WHERE id=$1"
                " AND lease_token=$2 RETURNING id;"
            ),
            '={{ [$("По одному сообщению").item.json.id,$execution.id] }}',
            750,
        ),
    ]
    links = {}
    connect(links, "Повтор доставки", "Аренда outbox")
    connect(links, "Аренда outbox", "Только записи outbox")
    connect(links, "Только записи outbox", "По одному сообщению")
    connect(links, "По одному сообщению", "Доставка Kafka", 1)
    connect(links, "Доставка Kafka", "Подтверждение outbox")
    connect(links, "Подтверждение outbox", "По одному сообщению")
    save("Повторная доставка транзакционного журнала", "equipment-outbox", nodes, links)


if __name__ == "__main__":
    main()
