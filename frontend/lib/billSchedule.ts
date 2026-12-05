// lib/billSchedule.ts — AA-1362 (bk-086): the due date a supplier's contract gives a bill of one kind (the bill form's
// "Contract due date"), from the schedule rows of GET /booking/supplier-bills/schedule. Same rule as the API
// (app/ops/supplier_schedule.py Schedule.due_for): a deposit bill is due on the deposit day, a balance bill on the
// balance day, a full bill on the balance day or, without a balance rule, on the deposit day; the earliest wins.

import type { BillKind, BillSchedule } from "./api/supplierBills";

type Due = Pick<BillSchedule, "deposit_due" | "balance_due">;

function dueOf(s: Due, kind: BillKind): string | null {
  if (kind === "deposit") return s.deposit_due;
  if (s.balance_due) return s.balance_due;
  return kind === "full" ? s.deposit_due : null;
}

/** The earliest contract due day of ``kind`` among the schedules (null when no contract sets one). */
export function contractDue(items: Due[], kind: BillKind): string | null {
  const days = items.map((s) => dueOf(s, kind)).filter((d): d is string => !!d);
  return days.sort()[0] ?? null;
}
