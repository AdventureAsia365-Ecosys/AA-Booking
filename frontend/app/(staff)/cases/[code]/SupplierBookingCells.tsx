"use client";
// app/(staff)/cases/[code]/SupplierBookingCells.tsx — cells of the Suppliers tab's bookings table and the confirm
// dialog's ref source line (split out of SuppliersTab.tsx).
// - BookingNet (AA-1403): the planned net, the supplier request it came from (code, who recorded the DMC's answer, for
//   the later supplier bill check), and a flag on a live booking without a net ("Create orders" skips it).
// - RefSource (AA-1403): under the confirm box of a requested booking, where the prefilled ref came from; staff check
//   it against the DMC's reply and still click Confirm on each booking.
// - BookingFiles (AA-682): the stored voucher / confirmation files, each downloaded with a short-lived link.

import { useMutation } from "@tanstack/react-query";
import { AlertTriangle, Download } from "lucide-react";
import { supplierBookingsApi, type OpsFile, type SupplierBooking } from "@/lib/api/supplierBookings";
import { DateText, LinkButton, Money, SPACE, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { answeredBy, netFlag, prefillRef, refKept } from "@/ui/booking/supplierRequestPrefill";
import { MSG } from "./SupplierBookingCells.messages";

export function BookingNet({ b }: { b: SupplierBooking }) {
  const t = useT(MSG);
  const flag = netFlag(b);
  const answer = b.request_answer;
  const by = answeredBy(answer);
  return (
    <span className="flex flex-col gap-1">
      {b.net_amount ? <Money amount={b.net_amount} currency={b.net_currency} /> : <span className="text-muted">—</span>}
      {b.net_amount && answer && (
        <span className="text-xs text-muted" title={by ? t("Answer recorded by {0}", by) : undefined}>
          {t("From {0}", answer.code)}
          {by ? ` · ${by}` : ""}
        </span>
      )}
      {flag && (
        <span
          className="flex items-center gap-1 text-xs font-medium text-warning"
          title={t("Create orders skips a booking without a net. Edit the booking to add it.")}
          data-testid="net-missing"
        >
          <AlertTriangle size={12} aria-hidden="true" /> {t(flag)}
        </span>
      )}
    </span>
  );
}

/** The source line under the confirm box; nothing when the box was not prefilled. `value` is the box's current text. */
export function RefSource({ b, value }: { b: SupplierBooking; value: string }) {
  const t = useT(MSG);
  if (!prefillRef(b) || !b.request_answer) return null;
  return (
    <span className="text-xs text-muted" data-testid="confirm-ref-source">
      {t("From {0} answered", b.request_answer.code)} <DateText value={b.request_answer.answered_at} />
      {". "}
      {refKept(value, b)
        ? t("Check it against the DMC's reply to the booking request or PO and edit it if it differs.")
        : t("You changed it: the booking keeps the ref you confirm.")}
    </span>
  );
}

export function BookingFiles({ b }: { b: SupplierBooking }) {
  const t = useT(MSG);
  const toast = useToast();
  const open = useMutation({
    mutationFn: (f: OpsFile) => supplierBookingsApi.download(f.id),
    onSuccess: (r) => window.open(r.url, "_blank", "noopener"),
    onError: (e) => toast.error(e instanceof Error ? e.message : "Something went wrong"),
  });
  if (!b.files.length) return <span className="text-xs text-muted">—</span>;
  return (
    <span className="flex flex-col gap-1">
      {b.files.map((f) => (
        <LinkButton
          key={f.id}
          size="sm"
          weight="regular"
          onClick={() => open.mutate(f)}
          className="max-w-[180px] overflow-hidden"
          style={{ gap: SPACE.xs }}
          title={t("Download {0} (link valid 5 minutes)", f.file_name)}
        >
          <Download size={12} className="shrink-0" />
          <span className="truncate">{f.kind === "supplier_voucher" ? t("Voucher") : t("Confirmation")} · {f.file_name}</span>
        </LinkButton>
      ))}
    </span>
  );
}
