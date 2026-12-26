"use client";
// app/(staff)/billing/_parts/BillFields.tsx — the labelled form field of the supplier bill drawer
// (moved out of BillDrawer.tsx for AA-1128 B5, which kept that file under its line budget). Labels are English
// catalogue text shown in the UI language through the phrasebook (useTx).

import { useTx } from "@/ui/local/useTx";

export function Field({ label, required = false, children, hint }: { label: string; required?: boolean; children: React.ReactNode; hint?: string }) {
  const tx = useTx();
  return (
    <label className="flex min-w-0 flex-col gap-1">
      <span className="text-xs font-semibold text-muted">
        {tx(label)} {required && <span className="text-danger">*</span>}
      </span>
      {children}
      {hint && <span className="text-xs text-muted">{tx(hint)}</span>}
    </label>
  );
}
