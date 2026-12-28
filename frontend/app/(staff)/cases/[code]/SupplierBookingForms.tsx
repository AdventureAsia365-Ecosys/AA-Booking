"use client";
// app/(staff)/cases/[code]/SupplierBookingForms.tsx — two drawers of a supplier booking on the Suppliers tab: what the
// agency's voucher prints, and the supplier's cancellation fee. Moved out of SuppliersTab.tsx (AA-1319, file size limit).

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { agencyOpsApi } from "@/lib/api/agencyOps";
import { supplierBookingsApi, type SupplierBooking } from "@/lib/api/supplierBookings";
import { Field, FormDrawer, Input, Textarea, useChanged } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./SuppliersTab.messages";

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

// AA-1075 (bk-12): the time and points the agency's voucher prints; never traveller names.
export function VoucherDetails({ b, onClose, onDone }: { b: SupplierBooking; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const [time, setTime] = useState(b.service_time ?? "");
  const [pickup, setPickup] = useState(b.pickup_point ?? "");
  const [dropoff, setDropoff] = useState(b.dropoff_point ?? "");
  const [note, setNote] = useState(b.voucher_note ?? "");
  const changed = useChanged({ time, pickup, dropoff, note });
  const save = useMutation({
    mutationFn: () =>
      supplierBookingsApi.update(b.id, {
        service_time: time || null,
        pickup_point: pickup.trim() || null,
        dropoff_point: dropoff.trim() || null,
        voucher_note: note.trim() || null,
      }),
    onSuccess: () => {
      onDone();
      onClose();
    },
  });
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Voucher details · {0}", b.code)}
      onSubmit={() => save.mutate()}
      busy={save.isPending}
      dirty={changed}
      error={save.isError ? errorText(save.error) : null}
    >
      <div className="flex flex-col gap-4">
        <p className="text-type-small text-muted">{t("Printed on the agency's voucher. Never write traveller names here.")}</p>
        <Field label={t("Time (local)")}>
          <Input type="time" value={time} onChange={(e) => setTime(e.target.value)} />
        </Field>
        <Field label={t("Pick-up point")}>
          <Input value={pickup} maxLength={200} onChange={(e) => setPickup(e.target.value)} placeholder={t("e.g. hotel lobby")} />
        </Field>
        <Field label={t("Drop-off point")}>
          <Input value={dropoff} maxLength={200} onChange={(e) => setDropoff(e.target.value)} />
        </Field>
        <Field label={t("Note on the voucher")}>
          <Textarea value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
    </FormDrawer>
  );
}

// AA-1075 (bk-14): what the supplier charges for the cancel; the profit pages count it until its bill is approved.
export function CancelFee({ b, onClose, onDone }: { b: SupplierBooking; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const [fee, setFee] = useState(b.supplier_cancel_fee ?? "");
  const [currency, setCurrency] = useState(b.supplier_cancel_fee_currency ?? b.net_currency ?? "USD");
  const changed = useChanged({ fee, currency });
  const save = useMutation({
    mutationFn: () => agencyOpsApi.supplierCancelFee(b.id, fee.trim() || null, fee.trim() ? currency : null),
    onSuccess: () => {
      onDone();
      onClose();
    },
  });
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Supplier's cancellation fee · {0}", b.code)}
      onSubmit={() => save.mutate()}
      busy={save.isPending}
      dirty={changed}
      error={save.isError ? errorText(save.error) : null}
    >
      <div className="flex flex-col gap-4">
        <p className="text-type-small text-muted">{t("What the supplier charges for this cancel. Leave it empty when it charges nothing.")}</p>
        <div className="grid grid-cols-[1fr_120px] gap-3">
          <Field label={t("Fee")}>
            <Input inputMode="decimal" value={fee} onChange={(e) => setFee(e.target.value)} />
          </Field>
          <Field label={t("Currency")}>
            <Input value={currency} maxLength={3} onChange={(e) => setCurrency(e.target.value.toUpperCase())} />
          </Field>
        </div>
      </div>
    </FormDrawer>
  );
}
