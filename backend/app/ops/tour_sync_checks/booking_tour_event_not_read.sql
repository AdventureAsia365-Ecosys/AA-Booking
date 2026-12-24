-- id: booking_tour_event_not_read
-- service: booking
-- compares: Booking has read every tour event (retired, restored) that CIS sent more than one hour ago
-- needs_empty_queue: yes
-- repair: look at the bk_tour_lifecycle_pull job in Booking (admin Jobs page) and retry it
SELECT count(*) AS count
FROM catalog.v_tour_lifecycle_outbox o
WHERE o.occurred_at < now() - interval '1 hour'
  AND NOT EXISTS (
      SELECT 1 FROM booking.inbox_events i
      WHERE i.source = 'cis' AND i.contract = 'catalog.tour' AND i.idempotency_key = o.idempotency_key)
