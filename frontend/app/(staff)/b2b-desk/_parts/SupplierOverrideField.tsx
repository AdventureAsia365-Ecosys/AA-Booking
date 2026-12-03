"use client";
// app/(staff)/b2b-desk/_parts/SupplierOverrideField.tsx — AA-1358: an administrator's reason to act before a
// supplier confirmed (accept an on-request line, book an agency booking). Shown to administrators only
// (supplier_gate.approve); everyone else waits for the supplier's yes. The reason is 20 to 500 characters and is kept
// in the audit log.

import { Field, Textarea, useCan } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./SupplierOverrideField.messages";

export const OVERRIDE_REASON_MIN = 20;

/** The reason to send: trimmed, or null when empty (pure). */
export function overrideText(value: string): string | null {
  const text = value.trim();
  return text ? text : null;
}

export function SupplierOverrideField({ value, onChange, action }: {
  value: string;
  onChange: (v: string) => void;
  action: "accept" | "book";
}) {
  const t = useT(MSG);
  const canOverride = useCan("supplier_gate.approve");
  if (!canOverride) return null;
  const label = action === "accept" ? t("Accept without the supplier's confirmation") : t("Book before every supplier confirmed");
  return (
    <Field
      label={label}
      hint={t("Administrator only. Leave empty to wait for the supplier. A reason of at least {0} characters is kept in the audit log.", OVERRIDE_REASON_MIN)}
    >
      <Textarea value={value} maxLength={500} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}
