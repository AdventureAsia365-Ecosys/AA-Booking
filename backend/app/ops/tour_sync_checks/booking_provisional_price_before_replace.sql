-- id: booking_provisional_price_before_replace
-- service: booking
-- compares: no trip plan of a replaced tour shows a provisional price that was set before the replacement and is not the tour's reference price now
-- needs_empty_queue: yes
-- repair: open the plan in Trip plans, compare its price with the reference price of the new tour and save the right one (or load a supplier price)
-- gate: no
-- datasets: Booking trip plans and prices
WITH replaced AS (
    SELECT o.source_system, o.source_id, max(o.occurred_at) AS at
    FROM catalog.v_tour_lifecycle_outbox o
    WHERE o.event = 'superseded'
    GROUP BY o.source_system, o.source_id),
provisional AS (
    SELECT p.source_id, r.at AS replaced_at,
           COALESCE((SELECT max(l.created_at)
                     FROM booking.audit_logs l
                     WHERE l.entity_type = 'trip_plan' AND l.entity_id = p.id
                       AND (l.after ? 'price_hint_amount' OR l.after ? 'price_hint')), p.created_at) AS set_at
    FROM booking.trip_plans p
    JOIN replaced r ON r.source_system = p.source_system AND r.source_id = p.source_id
    WHERE p.price_hint_amount IS NOT NULL
      AND p.price_hint_basis = 'per_person'
      AND (p.price_hint_amount, p.price_hint_currency) IS DISTINCT FROM (p.reference_amount, p.reference_currency)
      AND EXISTS (SELECT 1 FROM catalog.v_tour t
                  WHERE t.source_system = p.source_system AND t.source_id = p.source_id)
      AND NOT EXISTS (SELECT 1 FROM booking.trip_plan_prices b
                      WHERE b.trip_plan_id = p.id AND b.channel = 'b2b' AND b.valid_to >= CURRENT_DATE))
SELECT count(*) AS count, (array_agg(v.source_id ORDER BY v.replaced_at DESC))[1:10] AS examples
FROM provisional v
WHERE v.set_at < v.replaced_at
