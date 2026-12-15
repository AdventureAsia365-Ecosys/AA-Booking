# Out of scope today

> Detail page of [CONTEXT.md](../../CONTEXT.md): what Booking deliberately does not do yet (payment provider, e-invoice API, customer e-mail and more).
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

## Out of scope today

A payment provider (money is marked by hand, AA-682 D6), tax lines / the legal VAT e-invoice on the B2C invoices
(proforma only, D7; agency invoices carry a tax rule and the manually recorded e-invoice number, AA-1037), the
e-invoice provider API (later; phase 1 = manual `e_invoice_no`), invoice PDF and e-mail of agency invoices (only the
overdue reminders are e-mailed, AA-1037 G4; documents are printable HTML, no PDF renderer),
maker-checker on the other billing settings (tax rules, terms: audited only; the payment details and the default
issuer are pending changes since AA-1158), a customer notifications feed (the customer rows
of AA-682 are written but `booking.customer.v1` serves payments only; critic note 11),
**customer e-mail** (proposal send, invoice send and reminders write customer notification rows only and say so; the
only e-mail today is the staff new inquiry e-mail, AA-811), Booking-side SES bounce/complaint suppression, a catalog
sync of content (D4: live reads instead; the only catalog outbox consumer is the tour lifecycle pull, AA-986; the
AA-1029 bridge copies catalog keys and the reference price text only), catalog titles on trip case legs (Q11),
supply facts from a rate sheet (the import only prices existing hotels / services; the one exception is the
price-anchor service of a DMC package, AA-1360), the tax table (ADR 0005 d10),
contract document upload, supplier hard delete,
editing or withdrawing a pending pricing rule / FX row (append-only: enter a new row with another date), any use of
`shared.job`, the `trip_case.status_changed` back-channel, CIS grant migrations, the frontend's custom domain (the ECS
service `aa-booking-dev-admin` serves `booking.lumiguides.it.com` since AA-911, root `frontend/`).
