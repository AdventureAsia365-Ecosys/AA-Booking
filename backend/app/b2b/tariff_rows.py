"""The agency tariff's matrix read (:mod:`app.b2b.tariff`), kept in its own module since S307 so tariff.py stays within
the code-health file size."""

# S307 (AA-1209, C4.3 W50 finding 7): the served-tour lookup runs once per tour (``tours``), not once per price row
# (the old LATERAL ``catalog.v_tour`` read ran for every b2b price row before DISTINCT ON and LIMIT: ~136 ms, ~9,500
# buffers a call), and the component count only for the page's rows. Same rows, same order: a plan still needs its
# tour in ``catalog.v_tour`` before the LIMIT (the inner join), and DISTINCT ON / ORDER BY / LIMIT are unchanged.
ROWS_SQL = """
WITH plans AS MATERIALIZED (
    SELECT p.id, p.source_id FROM booking.trip_plans p
     WHERE p.sellable AND p.source_system = 'cis' AND ($2::text IS NULL OR p.source_id = $2)
       AND EXISTS (SELECT 1 FROM booking.trip_plan_prices pr
                    WHERE pr.trip_plan_id = p.id AND pr.channel = 'b2b' AND pr.valid_to >= $1)
), tours AS MATERIALIZED (
    SELECT DISTINCT ON (t.source_id) t.source_id, t.title, t.country, t.duration_days
      FROM catalog.v_tour t
     WHERE t.source_system = 'cis' AND t.source_id IN (SELECT k.source_id FROM plans k)
     ORDER BY t.source_id
), page AS MATERIALIZED (
    SELECT DISTINCT ON (p.source_id, pr.valid_from, pr.valid_to, pr.pax_min, pr.pax_max)
           p.id, p.source_id, pr.season, pr.peak, pr.valid_from, pr.valid_to, pr.pax_min, pr.pax_max,
           pr.rrp_amount, pr.currency, pr.computed, pr.overridden
      FROM plans p
      JOIN booking.trip_plan_prices pr ON pr.trip_plan_id = p.id AND pr.channel = 'b2b' AND pr.valid_to >= $1
      JOIN tours t ON t.source_id = p.source_id
     ORDER BY p.source_id, pr.valid_from, pr.valid_to, pr.pax_min, pr.pax_max, (pr.currency = 'USD') DESC,
              pr.currency
     LIMIT $3
)
SELECT r.id::text AS plan_id, r.source_id, t.title, t.country, t.duration_days,
       (SELECT count(*) FROM booking.trip_plan_components c WHERE c.trip_plan_id = r.id) AS components,
       r.season, r.peak, r.valid_from, r.valid_to, r.pax_min, r.pax_max,
       r.rrp_amount, r.currency::text AS rrp_currency, r.computed, r.overridden
FROM page r JOIN tours t ON t.source_id = r.source_id
ORDER BY r.source_id, r.valid_from, r.valid_to, r.pax_min, r.pax_max
"""
