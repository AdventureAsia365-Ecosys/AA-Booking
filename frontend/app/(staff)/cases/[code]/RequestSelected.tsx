"use client";
// app/(staff)/cases/[code]/RequestSelected.tsx — AA-1319: "Request selected" on the supplier bookings of a case. One click
// marks every selected booking that is still To request as requested, one call after another (each call locks the case),
// and goes on after a failure. It records that staff asked the suppliers; no e-mail is sent. The state lives in a hook the
// tab owns, so clearing the selection while it runs neither stops the run nor allows a second one.

import { useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { supplierBookingsApi, type SupplierBooking } from "@/lib/api/supplierBookings";
import { Button, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./RequestSelected.messages";

interface Failure {
  id: string;
  code: string;
  message: string;
}

export interface BulkRequest {
  running: boolean;
  failures: Failure[];
  run: (rows: SupplierBooking[], onAllDone: () => void) => Promise<void>;
}

async function requestOne(b: SupplierBooking): Promise<Failure | null> {
  try {
    await supplierBookingsApi.request(b.id);
    return null;
  } catch (e) {
    return { id: b.id, code: b.code, message: e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong" };
  }
}

/** `refresh` runs once, after the last call. */
export function useBulkRequest(refresh: () => void): BulkRequest {
  const t = useT(MSG);
  const toast = useToast();
  const busy = useRef(false); // a second click before the next render
  const [running, setRunning] = useState(false);
  const [failures, setFailures] = useState<Failure[]>([]);

  async function run(rows: SupplierBooking[], onAllDone: () => void) {
    if (busy.current || rows.length === 0) return;
    busy.current = true;
    setRunning(true);
    setFailures([]);
    const failed: Failure[] = [];
    for (const b of rows) {
      const f = await requestOne(b);
      if (f) failed.push(f);
    }
    busy.current = false;
    setRunning(false);
    setFailures(failed);
    if (failed.length === 0) {
      toast.success(t("{0} supplier bookings marked as requested", rows.length));
      onAllDone();
    }
    refresh();
  }
  return { running, failures, run };
}

export function RequestSelected({
  rows,
  clearSelection,
  bulk,
  primary,
}: {
  rows: SupplierBooking[];
  clearSelection: () => void;
  bulk: BulkRequest;
  /** False while the tab's primary button is Generate. */
  primary: boolean;
}) {
  const t = useT(MSG);
  const eligible = rows.filter((b) => b.status === "pending");
  const skipped = rows.length - eligible.length;
  return (
    <div className="flex min-w-0 flex-col items-start gap-1" data-testid="request-selected">
      <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Button
          size="sm"
          variant={primary ? "primary" : "secondary"}
          disabled={bulk.running || eligible.length === 0}
          onClick={() => bulk.run(eligible, clearSelection)}
        >
          {bulk.running ? t("Requesting…") : t("Request selected ({0})", eligible.length)}
        </Button>
        {skipped > 0 && <span className="text-xs text-body">{t("{0} already requested or closed: skipped", skipped)}</span>}
      </span>
      <span className="text-xs text-body">
        {eligible.length === 0
          ? t("Select a line that is still To request")
          : t("This records that you asked the suppliers. It sends no e-mail.")}
      </span>
    </div>
  );
}

/** The bookings the last run could not request, until they are requested or closed another way. */
export function RequestFailures({ bulk, items }: { bulk: BulkRequest; items: SupplierBooking[] }) {
  const t = useT(MSG);
  const tx = useTx();
  const open = bulk.failures.filter((f) => items.some((b) => b.id === f.id && b.status === "pending"));
  if (open.length === 0) return null;
  return (
    <div role="alert" className="mb-3 rounded-lg border border-danger-border bg-danger-soft px-4 py-3 text-type-small text-body">
      <p className="font-semibold text-ink">{t("{0} supplier bookings could not be requested. They are still selected.", open.length)}</p>
      <ul className="mt-1 flex flex-col gap-0.5">
        {open.map((f) => (
          <li key={f.id} className="break-words">
            <span className="font-medium text-ink">{f.code}</span>: {tx(f.message)}
          </li>
        ))}
      </ul>
    </div>
  );
}
