WITH saved AS (
INSERT INTO processing_errors(id,event_id,payload,error,workflow_execution_id) VALUES($1,$2,$3::jsonb,$4::jsonb,$5)
ON CONFLICT(id) DO UPDATE SET error=excluded.error RETURNING *
), pending AS (
INSERT INTO outbox(id,topic,payload) SELECT 'error:'||id,'equipment.errors',to_jsonb(saved) FROM saved
ON CONFLICT(id) DO UPDATE SET id=outbox.id RETURNING id
), inbox AS (
UPDATE event_inbox SET status='error',last_error=$4,updated_at=now() WHERE id=$1 RETURNING id
) SELECT id FROM pending;
