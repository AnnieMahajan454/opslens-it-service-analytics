-- Data integrity checks run at the end of every pipeline run.
-- Each row is one check; violations should be 0. Results go to ops.integrity_check.
-- Some checks duplicate a database constraint on purpose: they prove the
-- constraint is in place and keep working if a constraint is ever dropped.

SELECT 'incident_unknown_service' AS check_name, COUNT(*)::int AS violations
FROM core.incident i
LEFT JOIN ref.service s ON s.service_id = i.service_id
WHERE i.service_id IS NOT NULL AND s.service_id IS NULL

UNION ALL
SELECT 'change_unknown_service', COUNT(*)::int
FROM core.change_request c
LEFT JOIN ref.service s ON s.service_id = c.service_id
WHERE s.service_id IS NULL

UNION ALL
SELECT 'alert_unknown_service', COUNT(*)::int
FROM core.alert a
LEFT JOIN ref.service s ON s.service_id = a.service_id
WHERE s.service_id IS NULL

UNION ALL
SELECT 'alert_orphan_incident_link', COUNT(*)::int
FROM core.alert a
LEFT JOIN core.incident i ON i.incident_number = a.related_incident_number
WHERE a.related_incident_number IS NOT NULL AND i.incident_number IS NULL

UNION ALL
SELECT 'open_incident_with_resolved_at', COUNT(*)::int
FROM core.incident WHERE is_open AND resolved_at IS NOT NULL

UNION ALL
SELECT 'negative_resolution_time', COUNT(*)::int
FROM core.incident WHERE resolution_hours < 0

UNION ALL
SELECT 'incident_resolved_after_as_of', COUNT(*)::int
FROM core.incident i CROSS JOIN (SELECT MAX(as_of) AS as_of FROM mart.source_freshness) f
WHERE i.resolved_at > f.as_of

UNION ALL
SELECT 'open_alert_with_resolved_at', COUNT(*)::int
FROM core.alert WHERE status = 'open' AND resolved_at IS NOT NULL

UNION ALL
SELECT 'in_progress_change_with_actual_end', COUNT(*)::int
FROM core.change_request WHERE status = 'in_progress' AND actual_end IS NOT NULL

UNION ALL
SELECT 'service_missing_health_status', COUNT(*)::int
FROM ref.service s
LEFT JOIN mart.service_health h ON h.service_id = s.service_id
WHERE h.service_id IS NULL

UNION ALL
SELECT 'staging_events_after_as_of', COUNT(*)::int
FROM staging.incident_events e CROSS JOIN (SELECT MAX(as_of) AS as_of FROM mart.source_freshness) f
WHERE e.sys_updated_at > f.as_of;
