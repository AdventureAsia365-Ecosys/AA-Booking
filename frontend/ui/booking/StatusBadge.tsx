// ui/booking/StatusBadge.tsx
// AA-683 — Booking status badges (UI spec §1.3), one map per entity. AA-1391: `Pill` renders the kit Badge (no
// app-local chip styles); Booking's extra `orange` tone (Proposal sent / Sent / To pay) maps onto a kit tone.
// Labels are Title Case; only audit actions are upper-case (spec §1.3).

import { Send } from "lucide-react";
import type { CustomerStatus, TripCaseStatus, VersionBadge } from "@/lib/api/types";
import type { SupplierBookingStatus, SupplyState } from "@/lib/api/supplierBookings";
import type { TripCheckStatus } from "@/lib/api/tripChecks";
import type { PayoutState, SupplierBillStatus } from "@/lib/api/supplierBills";
import type { ReadinessStatus } from "@/lib/api/priceReadiness";
import { Badge, type Tone } from "@/ui/core/Badge";
import { enumLabel } from "@/ui/core/format";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./StatusBadge.messages";

export type BookingTone = "neutral" | "accent" | "success" | "warning" | "danger" | "info" | "purple" | "orange";

/** AA-1391 (visual refresh v2, live check of 09/12/2026): every Booking status chip is the kit Badge (light fill, 1px
 *  border in the tone, an icon per status tone, the danger-text token), not an app-local pill. The kit has no orange
 *  tone: "orange" (Proposal sent, Sent, To pay: AA waits on someone else) is the kit warning chip with a "sent" icon,
 *  so it still reads apart from the plain warning states without a colour of its own. */
const KIT_TONE: Record<BookingTone, Tone> = {
  neutral: "neutral",
  accent: "accent",
  success: "success",
  warning: "warning",
  danger: "danger",
  info: "info",
  purple: "purple",
  orange: "warning",
};

/** The 13 DB values of booking.trip_cases.status (Nghiệp S236 decision 4: keep all 13). */
export const TRIP_CASE_STATUS_META: Record<TripCaseStatus, { label: string; tone: BookingTone }> = {
  new_inquiry: { label: "New inquiry", tone: "accent" },
  discovery: { label: "Discovery", tone: "neutral" },
  building: { label: "Building", tone: "warning" },
  proposal_sent: { label: "Proposal sent", tone: "orange" },
  confirmed: { label: "Confirmed", tone: "info" },
  supplier_confirming: { label: "Supplier confirming", tone: "info" },
  invoice_sent: { label: "Invoice sent", tone: "info" },
  payment_pending: { label: "Payment pending", tone: "warning" },
  paid: { label: "Paid", tone: "success" },
  pre_departure: { label: "Pre-departure", tone: "success" },
  on_trip: { label: "On trip", tone: "purple" },
  completed: { label: "Completed", tone: "success" },
  cancelled: { label: "Cancelled", tone: "danger" },
};

export const VERSION_BADGE_META: Record<VersionBadge, { label: string; tone: BookingTone }> = {
  draft: { label: "Draft", tone: "neutral" },
  sent: { label: "Sent", tone: "orange" },
  approved: { label: "Approved", tone: "success" },
  superseded: { label: "Superseded", tone: "neutral" },
};

export const CUSTOMER_STATUS_META: Record<CustomerStatus, { label: string; tone: BookingTone }> = {
  lead: { label: "Lead", tone: "accent" },
  active: { label: "Active", tone: "success" },
  past: { label: "Past client", tone: "neutral" },
  blocked: { label: "Blocked", tone: "danger" },
};

/** AA-682 S1 (bk-026) supplier booking states. */
export const SUPPLIER_BOOKING_STATUS_META: Record<SupplierBookingStatus, { label: string; tone: BookingTone }> = {
  pending: { label: "To request", tone: "neutral" },
  requested: { label: "Requested", tone: "warning" },
  confirmed: { label: "Confirmed", tone: "success" },
  declined: { label: "Declined", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function SupplierBookingStatusBadge({ status }: { status: SupplierBookingStatus | string }) {
  const tx = useTx();
  const meta = SUPPLIER_BOOKING_STATUS_META[status as SupplierBookingStatus] ?? { label: status, tone: "neutral" as const };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}

/** AA-682 S2 (bk-027) trip check states; "Overdue" is shown for an open check past its due date. */
export const TRIP_CHECK_STATUS_META: Record<TripCheckStatus, { label: string; tone: BookingTone }> = {
  open: { label: "Open", tone: "warning" },
  done: { label: "Done", tone: "success" },
  not_applicable: { label: "Not applicable", tone: "neutral" },
};

export function TripCheckStatusBadge({ status, overdue = false }: { status: TripCheckStatus | string; overdue?: boolean }) {
  const t = useT(MSG);
  const tx = useTx();
  if (status === "open" && overdue) return <Pill tone="danger">{t("Overdue")}</Pill>;
  const meta = TRIP_CHECK_STATUS_META[status as TripCheckStatus] ?? { label: status, tone: "neutral" as const };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}

/** The computed supply badge of a sold case (design D1): "Confirmed & Booked" when every supplier confirmed, else
 *  "Suppliers n/m". Never a case status; nothing on a case with nothing to book. */
export function SupplyBadge({ supply }: { supply: SupplyState | null | undefined }) {
  const t = useT(MSG);
  if (!supply || supply.state === "none") return null;
  if (supply.state === "booked") {
    return (
      <Pill tone="success" title={t("Every supplier booking of this trip is confirmed")}>
        {t("Confirmed & Booked")}
      </Pill>
    );
  }
  const total = Math.max(supply.items_to_book, supply.live);
  const done = Math.min(supply.items_booked, total);
  return (
    <Pill tone="warning" title={t("{0} supplier booking(s) waiting, {1} declined", supply.waiting, supply.declined)}>
      {t("Suppliers {0}/{1}", done, total)}
    </Pill>
  );
}

/** AA-682 S4 (bk-030) supplier bill states. "Paid" is derived from the payouts only (never set by hand). */
export const SUPPLIER_BILL_STATUS_META: Record<SupplierBillStatus, { label: string; tone: BookingTone }> = {
  received: { label: "To approve", tone: "warning" },
  approved: { label: "To pay", tone: "orange" },
  paid: { label: "Paid", tone: "success" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function SupplierBillStatusBadge({ status, overdue = false }: { status: SupplierBillStatus | string; overdue?: boolean }) {
  const t = useT(MSG);
  const tx = useTx();
  if (overdue && (status === "received" || status === "approved")) return <Pill tone="danger">{t("Overdue")}</Pill>;
  const meta = SUPPLIER_BILL_STATUS_META[status as SupplierBillStatus] ?? { label: status, tone: "neutral" as const };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}

export const PAYOUT_STATE_META: Record<PayoutState, { label: string; tone: BookingTone }> = {
  live: { label: "Paid out", tone: "success" },
  voided: { label: "Voided", tone: "neutral" },
};

export function PayoutStateBadge({ state }: { state: PayoutState | string }) {
  const tx = useTx();
  const meta = PAYOUT_STATE_META[state as PayoutState] ?? { label: state, tone: "neutral" as const };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}

export const STAFF_STATUS_META = {
  active: { label: "Active", tone: "success" },
  inactive: { label: "Inactive", tone: "neutral" },
} as const satisfies Record<string, { label: string; tone: BookingTone }>;

export function Pill({
  tone = "neutral",
  dot = true,
  upper = false,
  children,
  title,
}: {
  tone?: BookingTone;
  /** The tone's icon in front of the label (status tones); `false` for a label chip. */
  dot?: boolean;
  upper?: boolean;
  children: React.ReactNode;
  title?: string;
}) {
  const tx = useTx();
  const icon = tone === "orange" && dot ? <Send size={12} strokeWidth={2.2} aria-hidden="true" style={{ flexShrink: 0 }} data-kit-badge-icon="" /> : undefined;
  if (!title) {
    return (
      <Badge tone={KIT_TONE[tone]} dot={dot} icon={icon} caps={upper}>
        {children}
      </Badge>
    );
  }
  // With help text: the kit Badge puts its own `title` (the label) on the chip when its child is a plain string, and
  // the browser shows the innermost title, which would hide the help. So the label goes in as an element (the kit's
  // ellipsis span, with the kit's enum label for a machine token) and the help sits on the wrapper alone.
  const label = typeof children === "string" ? enumLabel(children) : children;
  return (
    <span title={tx(title)} data-pill-help="" className="inline-flex min-w-0 max-w-full">
      <Badge tone={KIT_TONE[tone]} dot={dot} icon={icon} caps={upper}>
        <span style={{ overflow: "hidden", textOverflow: "ellipsis", minWidth: 0 }}>{label}</span>
      </Badge>
    </span>
  );
}

/** AA-1029: price readiness of a trip plan (Pricing → Price readiness, the rate-sheet impact). */
export const PRICE_READINESS_META: Record<ReadinessStatus, { label: string; tone: BookingTone }> = {
  priced: { label: "Priced", tone: "success" },
  hand_priced: { label: "Priced by hand", tone: "info" },
  missing_rates: { label: "Missing rates", tone: "warning" },
  missing_fx: { label: "Missing FX rate", tone: "warning" },
  no_rule: { label: "No pricing rule", tone: "danger" },
  no_components: { label: "No components", tone: "neutral" },
  inactive_component: { label: "Inactive component", tone: "danger" },
};

export function PriceReadinessBadge({ status }: { status: ReadinessStatus | string }) {
  const tx = useTx();
  const meta = PRICE_READINESS_META[status as ReadinessStatus] ?? { label: status, tone: "neutral" as const };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}

export function TripCaseStatusBadge({ status }: { status: TripCaseStatus | string }) {
  const tx = useTx();
  const meta = TRIP_CASE_STATUS_META[status as TripCaseStatus] ?? { label: status, tone: "neutral" as const };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}

export function VersionBadgePill({ badge }: { badge: VersionBadge | string }) {
  const tx = useTx();
  const meta = VERSION_BADGE_META[badge as VersionBadge] ?? { label: badge, tone: "neutral" as const };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}

export function CustomerStatusBadge({ status }: { status: CustomerStatus | string }) {
  const tx = useTx();
  const meta = CUSTOMER_STATUS_META[status as CustomerStatus] ?? { label: status, tone: "neutral" as const };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}

/** Generic entry point: `<StatusBadge kind="trip_case" value="building" />`. */
export function StatusBadge({
  kind,
  value,
}: {
  kind: "trip_case" | "version" | "customer" | "staff";
  value: string;
}) {
  const tx = useTx();
  if (kind === "trip_case") return <TripCaseStatusBadge status={value} />;
  if (kind === "version") return <VersionBadgePill badge={value} />;
  if (kind === "customer") return <CustomerStatusBadge status={value} />;
  const meta = STAFF_STATUS_META[value as keyof typeof STAFF_STATUS_META] ?? { label: value, tone: "neutral" };
  return <Pill tone={meta.tone}>{tx(meta.label)}</Pill>;
}
