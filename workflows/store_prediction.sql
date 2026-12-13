WITH event_data AS (SELECT $1::jsonb AS e, $2::jsonb AS p), stored AS (
INSERT INTO predictions(event_id,equipment_id,features,prediction,failure_probability,risk,model_version,event_timestamp,received_at,processed_at,processing_ms,mode,workflow_execution_id)
SELECT (e->>'event_id')::uuid,e->>'equipment_id',e->'features',(p->>'prediction')::smallint,
(p->>'failure_probability')::float,p->>'risk',p->>'model_version',(e->>'timestamp')::timestamptz,
$3::timestamptz,(p->>'processed_at')::timestamptz,(p->>'processing_ms')::float,COALESCE(e->>'mode','normal'),$4
FROM event_data ON CONFLICT(event_id) DO UPDATE SET event_id=predictions.event_id RETURNING *
), pending AS (
INSERT INTO outbox(id,topic,payload) SELECT event_id::text,'equipment.predictions',to_jsonb(stored) FROM stored
ON CONFLICT(id) DO UPDATE SET id=outbox.id RETURNING id
), inbox AS (
UPDATE event_inbox SET status='completed',updated_at=now() WHERE id=($1::jsonb->>'event_id') RETURNING id
) SELECT id FROM pending;
