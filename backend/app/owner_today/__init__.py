"""AA-1394 — the business owner's Today (root ADR 0025 decision 5 and Note S308).

The business owner approves prices and tour content and decides payouts, supplier bank changes and terms. Her home is
Booking ``/today``, and this package answers its business-owner part (``GET /booking/today/owner``):

- :mod:`.access`: who sees it. The CIS ``is_business_owner`` marker, read server side and uncached (fail closed), or
  the tech lead (the platform owner marker ``is_owner``) asking for a preview with ``?preview=true``. Everyone else
  gets ``viewer: null`` and nothing else (the page then draws the ordinary Today).
- :mod:`.decide`: the "Only you decide" band: tour price versions (:mod:`.price_versions`), supplier bills to pay and
  to approve, supplier bank-detail changes, partner terms clauses, agency prices and billing-detail changes, each queue
  counted like its list page (the My work tiles where one exists) with its first named items: amount, how long it has
  waited and the change.
- :mod:`.business`: the B2B funnel of this month, sellable tours by country and the pilot agencies.

Display only: every approval still runs through the existing approve endpoint, which checks the capability, the
maker-checker rule and the self-approval switches again. Nothing here writes.
"""
