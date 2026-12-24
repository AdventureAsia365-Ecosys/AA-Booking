-- id: booking_tour_address_shared
-- service: booking
-- compares: every live tour has its own web address on TripPlanner
-- needs_empty_queue: no
-- repair: change the slug of one of the tours
-- datasets: TripPlanner pages and saved trips
SELECT r.bad_tours AS count
FROM (
WITH t AS (SELECT source_id, slug, left(replace(source_id, '-', ''), 8) AS suffix
FROM catalog.v_tour),
bad AS (
  SELECT source_id, 'suffix_shared' AS why
FROM t
WHERE suffix IN (SELECT suffix
FROM t
GROUP BY suffix HAVING count(*) > 1)
 
UNION ALL
  SELECT source_id, 'bad_slug'
FROM t
  
WHERE slug IS NULL OR slug !~ '^[a-z0-9]+(-[a-z0-9]+)*-[0-9a-f]{8}$' OR right(slug, 8) <> suffix)
SELECT count(*) AS bad_tours, count(*) FILTER (WHERE why = 'suffix_shared') AS suffix_shared,
       (array_agg(source_id ORDER BY source_id))[1:10] AS examples
 
FROM bad
) r
