"use client";
// app/(staff)/cases/[code]/SuppliersTabParts.tsx — parts of the Suppliers tab, moved out of SuppliersTab.tsx (AA-1319,
// size and complexity limits): the "Add booking" / "Generate from approved version" buttons with the reason Generate is
// off, the Status cell of a booking, and the items of the approved version without a live booking.

import Link from "next/link";
import { Plus, Sparkles } from "lucide-react";
import { DECLINE_LABEL, versionItems, type CaseSupplierBookings, type SupplierBooking, type UnbookedItem } from "@/lib/api/supplierBookings";
import { Button, Pill, Section, SupplierBookingStatusBadge } from "@/ui";
import { generateBlockedReason } from "@/ui/booking/caseNextStep";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./SuppliersTab.messages";

type Unbooked = CaseSupplierBookings["unbooked_items"] | undefined;

const SKIP_LABEL: Record<NonNullable<UnbookedItem["skip_reason"]>, string> = {
  booked: "Booked",
  no_supplier: "No supplier on this item",
  b2b_line_closed: "Agency told: declined or cancelled",
};

/** Generate has something to book: creating bookings is then the next step of the case. */
export function hasBookable(items: Unbooked): boolean {
  return !!items?.some((i) => i.bookable);
}

export function BookingActions({ items, busy, onAdd, onGenerate }: { items: Unbooked; busy: boolean; onAdd: () => void; onGenerate: () => void }) {
  const t = useT(MSG);
  const canGenerate = hasBookable(items);
  return (
    <span className="flex flex-wrap gap-2">
      <Button variant="ghost" onClick={onAdd}>
        <Plus size={14} /> {t("Add booking")}
      </Button>
      {/* AA-1319: primary only while creating bookings is the next step of the case. */}
      <Button variant={canGenerate ? "primary" : "ghost"} disabled={busy || !canGenerate} onClick={onGenerate}>
        <Sparkles size={14} /> {t("Generate from approved version")}
      </Button>
      <GenerateReason items={items} />
    </span>
  );
}

function GenerateReason({ items }: { items: Unbooked }) {
  const t = useT(MSG);
  const reason = generateBlockedReason(items);
  if (!reason) return null;
  return (
    <span className="basis-full text-xs text-muted" data-testid="generate-reason">
      {reason === "all_booked"
        ? t("Every item has a booking or needs none")
        : t("The items left cannot be generated: see the reason on each below")}
    </span>
  );
}

export function VersionItemsCard({ data, writable, onBook }: { data: CaseSupplierBookings; writable: boolean; onBook: (item: UnbookedItem) => void }) {
  const t = useT(MSG);
  const items = versionItems(data);
  if (items.length === 0) return null;
  return (
    <Section title={t("Items without a live booking")} description={t("Rooms and services of the approved version that no live supplier booking covers.")}>
      <ul className="flex flex-col divide-y divide-line2 text-type-small">
        {items.map((i) => (
          <VersionItemRow key={i.version_item_id} i={i} writable={writable} onBook={onBook} />
        ))}
      </ul>
    </Section>
  );
}

function VersionItemRow({ i, writable, onBook }: { i: UnbookedItem; writable: boolean; onBook: (item: UnbookedItem) => void }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 py-2">
      <span className="min-w-0">
        <span className="font-medium text-ink">
          {t("Item")} {i.position}
        </span>{" "}
        · {i.supply_label ?? i.title}
      </span>
      {!i.bookable && (
        <Pill tone="neutral" dot={false}>
          {tx(SKIP_LABEL[i.skip_reason ?? "booked"])}
        </Pill>
      )}
      {i.bookable && writable && (
        <Button size="sm" variant="ghost" onClick={() => onBook(i)}>
          {t("Book with another supplier")}
        </Button>
      )}
    </li>
  );
}

/** The Status column: the status with its refs, the supplier's answer or fee, and the agency line it answers. */
export function BookingStatusCell({ b }: { b: SupplierBooking }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <span className="flex flex-col gap-1">
      <SupplierBookingStatusBadge status={b.status} />
      {b.confirmation_ref && <span className="text-xs text-muted">{t("Ref")} {b.confirmation_ref}</span>}
      {b.hotel_confirmation_ref && <span className="text-xs text-muted">{t("Hotel ref")} {b.hotel_confirmation_ref}</span>}
      {b.decline_code && <span className="text-xs text-muted">{tx(DECLINE_LABEL[b.decline_code])}</span>}
      {b.service_time && <span className="text-xs text-muted">{t("At")} {b.service_time}{b.pickup_point ? ` · ${b.pickup_point}` : ""}</span>}
      {b.supplier_cancel_fee && (
        <span className="text-xs text-muted">
          {t("Supplier fee {0}", b.supplier_cancel_fee)} {b.supplier_cancel_fee_currency}
        </span>
      )}
      {b.cancel_reason && (
        <span className="max-w-[200px] truncate text-xs text-muted" title={tx(b.cancel_reason)}>
          {tx(b.cancel_reason)}
        </span>
      )}
      {b.b2b_line && (
        <Link href="/b2b-desk" className="text-xs text-accent-deep hover:underline" title={t("This booking answers an on-request line of the agency")}>
          {t("B2B line {0}: {1}", b.b2b_line.line_ref, b.b2b_line.status.replace("_", " "))}
        </Link>
      )}
    </span>
  );
}
