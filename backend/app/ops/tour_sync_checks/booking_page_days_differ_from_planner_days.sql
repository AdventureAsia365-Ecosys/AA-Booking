-- id: booking_page_days_differ_from_planner_days
-- service: booking
-- compares: the days on a tour page and the days the trip planner opens are the same
-- needs_empty_queue: yes
-- repair: run the place backfill of CIS for the tours listed by lineage check TP-13, then plan again
-- datasets: TripPlanner pages and saved trips
SELECT r.n AS count
FROM (
WITH txt AS (SELECT source_id, array_agg(day_number ORDER BY day_number) AS days
FROM catalog.v_tour_day
GROUP BY source_id), geo AS (SELECT source_id, array_agg(day_index ORDER BY day_index) AS days, bool_or(is_stale) AS stale
FROM catalog.v_tour_day_route
GROUP BY source_id), bad AS (SELECT t.source_id, t.text_updated_at, (x.source_id IS NULL) AS no_text_days, (g.source_id IS NULL) AS no_route_days
FROM catalog.v_tour t
LEFT JOIN txt x ON x.source_id = t.source_id
LEFT JOIN geo g ON g.source_id = t.source_id
WHERE (x.days IS DISTINCT
FROM g.days OR COALESCE(g.stale, false) OR (x.days IS NULL
AND COALESCE(t.duration_days, 1) > 1))) SELECT count(*) AS n, count(*) FILTER (WHERE text_updated_at >= timestamptz '2026-12-15 00:00+00') AS n_since_15_12, count(*) FILTER (WHERE no_text_days) AS no_text_days, count(*) FILTER (WHERE no_route_days) AS no_route_days, (array_agg(source_id ORDER BY text_updated_at DESC))[1:10] AS examples
FROM bad
) r
