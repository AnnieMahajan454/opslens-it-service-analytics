-- Ad-hoc analysis queries against the OpsLens model (run after the pipeline).

-- Open backlog by service and SLA status at the snapshot
SELECT COALESCE(s.service_name, '(unmapped)') AS service,
       i.sla_status,
       COUNT(*)                               AS open_incidents,
       ROUND(AVG(i.age_hours), 1)             AS avg_age_hours
FROM core.incident i
LEFT JOIN ref.service s ON s.service_id = i.service_id
WHERE i.is_open
GROUP BY 1, 2
ORDER BY 1, 2;

-- Resolution performance by priority (resolved incidents only)
SELECT priority,
       COUNT(*)                                                         AS resolved,
       ROUND(100.0 * AVG(CASE WHEN made_sla_source THEN 1 ELSE 0 END), 2) AS sla_met_pct,
       ROUND(AVG(resolution_hours), 1)                                  AS mean_hours,
       ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY resolution_hours)::numeric, 1) AS median_hours
FROM core.incident
WHERE resolution_hours IS NOT NULL
GROUP BY priority, priority_level
ORDER BY priority_level;

-- Assignment groups holding the most breached open incidents
SELECT assignment_group,
       COUNT(*) FILTER (WHERE sla_status = 'Breached') AS breached_open,
       COUNT(*)                                        AS open_total
FROM core.incident
WHERE is_open
GROUP BY assignment_group
ORDER BY breached_open DESC
LIMIT 10;

-- Alert acknowledgement time by severity (synthetic data)
SELECT severity,
       COUNT(*)                                                              AS alerts,
       ROUND(100.0 * AVG(CASE WHEN acknowledged THEN 1 ELSE 0 END), 1)       AS ack_pct,
       ROUND(AVG(EXTRACT(EPOCH FROM acknowledged_at - first_detected_at) / 60)::numeric, 1) AS avg_minutes_to_ack
FROM core.alert
GROUP BY severity;

-- Latest pipeline runs and their source outcomes
SELECT r.run_id, r.as_of, r.status, l.source_name, l.status AS source_status,
       l.rows_loaded, l.rows_rejected, l.max_event_at
FROM ops.pipeline_run r
JOIN ops.source_load l USING (run_id)
ORDER BY r.run_id DESC, l.source_name
LIMIT 25;
