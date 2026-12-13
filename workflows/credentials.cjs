const { writeFileSync } = require("node:fs");
const password = process.env.APP_PASSWORD;
if (!password || password === "CHANGE_ME") throw new Error("Сначала создайте секреты");
const credentials = [
  { id: "equipmentKafka", name: "Kafka оборудования", type: "kafka",
    data: { clientId: "equipment-n8n", brokers: "kafka:9092", ssl: false, authentication: false } },
  { id: "equipmentPostgres", name: "Журнал оборудования", type: "postgres",
    data: { host: "postgres", database: "equipment", user: "equipment", password,
            port: 5432, ssl: "disable" } },
];
writeFileSync(process.argv[2], JSON.stringify(credentials), { mode: 0o600 });
