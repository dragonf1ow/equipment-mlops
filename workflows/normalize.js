const raw = $json.message ?? $json.value ?? $json;
let payload;
try { payload = typeof raw === "string" ? JSON.parse(raw) : raw; }
catch (error) { payload = {invalid_json: String(raw), parse_error: String(error.message)}; }
if (!payload || typeof payload !== "object" || Array.isArray(payload)) payload = {invalid_payload: payload};
const id = typeof payload.event_id === "string" ? payload.event_id : `invalid:${$json.topic ?? "telemetry"}:${$json.partition ?? 0}:${$json.offset ?? JSON.stringify(payload)}`;
return [{json: {id, payload}}];
