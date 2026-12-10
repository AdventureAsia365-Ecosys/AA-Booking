"use client";
// ui/booking/ProposeFormDrawer.tsx
// AA-1241 (S300 UI audit P2-08, batch B5 P1, decision D4) — the Booking form of the kit ProposeDrawer: every pricing
// change that a second person approves is proposed here, so the whole Pricing area has one maker-checker style
// ("Propose …" title, the object band, the fields, what changes, who approves, "Cancel / Submit for approval").
// It adds to the kit drawer what FormDrawer gives Booking forms: the title through the phrasebook and the list of a
// 422's field errors under the form. The reason field is off by default here: Booking pricing rows carry their own
// note or reason field, which is what the approver reads.

import { ProposeDrawer, type ProposeAnswer, type ProposeDrawerProps } from "../core/ProposeDrawer";
import type { FieldError } from "@/lib/api/client";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { fieldName } from "./FormDrawer";
import { MSG } from "./ProposeFormDrawer.messages";

export type ProposeFormDrawerProps = Omit<ProposeDrawerProps, "open" | "onSubmit" | "error"> & {
  /** Open by default: the pricing pages mount the drawer only while it is shown. */
  open?: boolean;
  onSubmit: (answer: ProposeAnswer) => void;
  error?: string | null;
  fieldErrors?: FieldError[];
};

/** The error block under the form: the page's message and the 422 field errors ("pax: …"). Null when there is none. */
export function proposeErrorText(error: string | null | undefined, fieldErrors: FieldError[], tx: (s: string) => string) {
  if (!error && fieldErrors.length === 0) return null;
  return (
    <>
      {error && <p className="m-0">{tx(error)}</p>}
      {fieldErrors.length > 0 && (
        <ul className="mt-1 list-disc pl-4">
          {fieldErrors.map((f, i) => (
            <li key={i}>
              <span className="font-medium">{fieldName(f) || "form"}</span>: {tx(f.msg)}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function ProposeFormDrawer({ open = true, title, error, fieldErrors = [], reason = false, whoCanApprove, ...rest }: ProposeFormDrawerProps) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <ProposeDrawer
      {...rest}
      open={open}
      title={tx(title)}
      reason={reason}
      whoCanApprove={whoCanApprove ?? t("Another staff member with pricing rights approves it before it is used. You cannot approve your own.")}
      error={proposeErrorText(error, fieldErrors, tx)}
    />
  );
}
