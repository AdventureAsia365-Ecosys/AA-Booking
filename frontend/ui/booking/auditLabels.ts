// ui/booking/auditLabels.ts
// AA-1226 — the Booking labels of stored enum values in an audit entry (kit ChangeDiff `valueLabel`, and `localizeText`
// for summaries): a status reads with the label its badge uses on the record's own page ("received" -> "To approve" on
// a supplier bill). Values with no Booking label fall back to the kit's words ("pre_departure" -> "Pre departure").
// The English label goes through useTx() where it is rendered (the phrasebook has the Vietnamese side).

import {
  CUSTOMER_STATUS_META,
  SUPPLIER_BILL_STATUS_META,
  SUPPLIER_BOOKING_STATUS_META,
  TRIP_CASE_STATUS_META,
  TRIP_CHECK_STATUS_META,
} from "./StatusBadge";
import { AUDIT_STATUS_LABELS } from "./auditStatusLabels";

type Meta = Readonly<Record<string, { label: string }>>;

const STATUS_BY_ENTITY: Readonly<Record<string, Meta>> = {
  // AA-1328: suppliers, departures, agency invoices and agency payments read their page's words too.
  ...AUDIT_STATUS_LABELS,
  trip_case: TRIP_CASE_STATUS_META,
  customer: CUSTOMER_STATUS_META,
  supplier_booking: SUPPLIER_BOOKING_STATUS_META,
  trip_case_check: TRIP_CHECK_STATUS_META,
  supplier_bill: SUPPLIER_BILL_STATUS_META,
};

/** Fields that hold a status of the record (a status move writes `from` / `to`). */
const STATUS_FIELDS = new Set(["status", "from", "to", "from_status", "to_status"]);

/** The English label of `value` in the field `field` of a record of `entityType`, or null. A status field uses the
 *  record type's status labels; free text (`field` "") the record type's, then the trip case ones, which are the
 *  states the automatic summaries name ("pre_departure -> on_trip"). */
export function auditValueLabel(entityType: string, field: string, value: string): string | null {
  const own: Meta | undefined = STATUS_BY_ENTITY[entityType];
  if (STATUS_FIELDS.has(field)) return own?.[value]?.label ?? null;
  if (field !== "") return null;
  return (own?.[value] ?? (TRIP_CASE_STATUS_META as Meta)[value])?.label ?? null;
}
