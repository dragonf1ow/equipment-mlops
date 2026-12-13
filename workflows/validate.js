const event = $json.payload;
const reasons = [];
const required = ["event_id","equipment_id","timestamp","features"];
if (required.some(key => !(key in event))) reasons.push("Не заполнены обязательные поля");
if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(event.event_id ?? "")) reasons.push("Некорректный UUID");
if (!/^[a-z0-9_-]{1,64}$/i.test(event.equipment_id ?? "")) reasons.push("Некорректный идентификатор оборудования");
if (!Number.isFinite(Date.parse(event.timestamp)) || !/(Z|[+-]\d{2}:\d{2})$/.test(event.timestamp ?? "")) reasons.push("Некорректное время");
if (Object.keys(event).some(k => ![...required,"mode"].includes(k))) reasons.push("Неизвестные поля события");
if (event.mode !== undefined && !["normal","drift","recovery"].includes(event.mode)) reasons.push("Некорректный режим");
const features = event.features ?? {};
const bounds = {air_temperature:[250,350],process_temperature:[250,400],rotational_speed:[100,5000],torque:[0,150],tool_wear:[0,500]};
for (const [key,[low,high]] of Object.entries(bounds)) {
  const value = features[key];
  if (typeof value !== "number" || !Number.isFinite(value) || value < low || value > high) reasons.push(`Некорректный признак ${key}`);
}
if (!["L","M","H"].includes(features.type)) reasons.push("Некорректный тип оборудования");
if (Object.keys(features).some(k => ![...Object.keys(bounds),"type"].includes(k))) reasons.push("Неизвестный признак");
if (features.process_temperature < features.air_temperature) reasons.push("Температура процесса ниже окружающей");
return [{json:{...$json, event, valid:reasons.length === 0, validation_errors:reasons}}];
