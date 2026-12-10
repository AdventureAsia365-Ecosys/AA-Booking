"use client";
// app/(staff)/cases/[code]/PretravelCard.tsx — AA-1363 (bk-094): the pre-travel gates of a B2B trip on the Suppliers
// tab. "Ready to travel" lists what keeps the trip from moving to Pre-departure and On trip (an agency line still on the
// B2B desk, a tour line without a confirmed supplier booking, a supplier booking waiting or not made), and the supplier
// bookings to reconfirm before the start (T-N, the Pricing > Policy value supplier_reconfirm_days), each with a
// Reconfirm action (ops.write; audited). Kept out of SuppliersTab.tsx (file size limit).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCheck } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { supplierBookingsApi, type SupplyBlocker } from "@/lib/api/supplierBookings";
import type { TripCaseDetail } from "@/lib/api/types";
import { Button, DateText, Pill, Section, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./PretravelCard.messages";

// The sentence of each blocker kind, by message key ({0} = the line ref, booking code or item position).
const KIND_KEY: Record<SupplyBlocker["kind"], keyof typeof MSG.en> = {
  desk_open: "Line {0} is still on the B2B desk",
  tour_no_parts: "Tour line {0} has no confirmed supplier booking",
  booking_waiting: "{0} waits for the supplier",
  item_not_booked: "Item {0} has no supplier booking",
  part_not_booked: "Tour component {0} has no supplier booking",
};

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

export function PretravelCard({ c, canWrite, sold }: { c: TripCaseDetail; canWrite: boolean; sold: boolean }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const b2b = c.channel === "b2b" && sold;
  // The tab's supplier bookings (shared cache): each change there reads the readiness again.
  const bookings = useQuery({ queryKey: ["supplier-bookings", c.code], queryFn: () => supplierBookingsApi.forCase(c.code) });
  const key = ["trip-readiness", c.code, bookings.dataUpdatedAt];
  const q = useQuery({ queryKey: key, queryFn: () => supplierBookingsApi.readiness(c.code), enabled: b2b });
  const reconfirm = useMutation({
    mutationFn: (id: string) => supplierBookingsApi.reconfirm(id),
    onSuccess: (b) => {
      toast.success(t("{0} reconfirmed", b.code));
      qc.invalidateQueries({ queryKey: ["supplier-bookings", c.code] });
    },
    onError: (e) => toast.error(errorText(e)),
  });
  if (!b2b || !q.data) return null;
  const r = q.data;
  const rc = r.reconfirm;
  return (
    <Section
      testId="pretravel-card"
      title={
        <span className="flex flex-wrap items-center gap-2">
          {t("Ready to travel")}
          <Pill tone={r.ready ? "success" : "warning"}>{r.ready ? t("Ready") : t("{0} open", r.blockers.length)}</Pill>
        </span>
      }
      description={t("The trip moves to Pre-departure and On trip only when every line and supplier booking is confirmed and the supplier bookings of the trip were reconfirmed close to the start.")}
    >
      <div className="flex flex-col gap-3 text-type-small">
        {r.blockers.length > 0 ? (
          <ul className="flex flex-col divide-y divide-line2" aria-label={t("What still blocks the trip")}>
            {r.blockers.map((b) => (
              <li key={`${b.kind}-${b.ref}`} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                <span>{t(KIND_KEY[b.kind] ?? "{0} is not ready", b.ref)}</span>
                {b.service_date && <DateText value={b.service_date} className="text-muted" />}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-body">{t("Every line and supplier booking is confirmed.")}</p>
        )}
        {rc.from_date && (
          <p className="text-muted">
            {t("Reconfirm each supplier booking of the trip from {0} days before the start", rc.days)} (
            <DateText value={rc.from_date} />
            ).
          </p>
        )}
        {rc.missing.length > 0 && (
          <ul className="flex flex-col divide-y divide-line2" aria-label={t("Supplier bookings to reconfirm")}>
            {rc.missing.map((m) => (
              <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                <span>{t("{0} is not reconfirmed yet", m.code)}</span>
                {canWrite && rc.open && (
                  <Button size="sm" variant="ghost" disabled={reconfirm.isPending} onClick={() => reconfirm.mutate(m.id)}>
                    <CheckCheck size={14} /> {t("Reconfirm")}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Section>
  );
}
