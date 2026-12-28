// app/(staff)/cases/[code]/supplierBookingMenu.ts — the row menu of a supplier booking on the Suppliers tab, moved out of
// SuppliersTab.tsx (AA-1319). A booking of an on-request agency line is answered (Confirm, Declined) only with
// b2b_desk.write: without it the two items are left out. A cancel the confirmed agency line blocks says so.

import type { SupplierBooking } from "@/lib/api/supplierBookings";
import type { RowMenuItem } from "@/ui";
import type { useT } from "@/ui/core/useI18n";
import type { MSG } from "./SuppliersTab.messages";

export type BookingDialogKind = "confirm" | "decline" | "cancel" | "rerequest" | "voucher" | "fee";

export interface BookingMenuContext {
  t: ReturnType<typeof useT<typeof MSG.en>>;
  canDesk: boolean;
  canPrice: boolean;
  request: (b: SupplierBooking) => void;
  open: (kind: BookingDialogKind, b: SupplierBooking) => void;
}

function supplierItems(b: SupplierBooking, m: BookingMenuContext): RowMenuItem[] {
  const { t, open } = m;
  if (b.status === "pending") return [{ label: t("Mark as requested"), onSelect: () => m.request(b) }];
  if (b.status === "requested" && (!b.b2b_line || m.canDesk)) {
    return [
      { label: t("Confirm…"), onSelect: () => open("confirm", b) },
      { label: t("Declined by supplier…"), onSelect: () => open("decline", b) },
    ];
  }
  if (b.status === "confirmed" && !b.b2b_line) return [{ label: t("Change with supplier…"), onSelect: () => open("rerequest", b) }];
  return [];
}

function cancelItem(b: SupplierBooking, m: BookingMenuContext): RowMenuItem {
  const blocked = b.b2b_line?.status === "confirmed";
  return {
    label: blocked ? m.t("Cancel booking (agency line is confirmed)") : m.t("Cancel booking…"),
    danger: true,
    divider: true,
    onSelect: () => m.open("cancel", b),
    disabled: blocked,
  };
}

export function bookingMenu(b: SupplierBooking, m: BookingMenuContext): RowMenuItem[] {
  const items = supplierItems(b, m);
  // AA-1075 (bk-12, bk-14): the agency voucher's time and points; the supplier's fee once cancelled.
  if (b.live) items.push({ label: m.t("Voucher details…"), onSelect: () => m.open("voucher", b) });
  if (b.status === "cancelled" && m.canPrice) {
    items.push({ label: m.t("Supplier's cancellation fee…"), onSelect: () => m.open("fee", b) });
  }
  if (b.live) items.push(cancelItem(b, m));
  return items;
}
