"use client";
// ui/booking/FormDrawer.tsx
// AA-683 — edits in a side drawer (UI spec §5): the kit Drawer + a <form>, a Cancel / Save footer, a
// dirty guard (closing with unsaved changes asks first) and the field errors of a 422 answer.
// AA-1238: the guard is the kit question (useUnsavedClose), never window.confirm. `dirty` means different from what was
// opened (useChanged). Without `onSubmit` the main button only closes the drawer, so it asks like Cancel does.

import { Drawer } from "../core/Drawer";
import { Button } from "../core/primitives";
import type { FieldError } from "@/lib/api/client";
import { useUnsavedClose } from "@/ui/core/useUnsavedClose";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./FormDrawer.messages";

/** "body.pax" → "pax": the field name of a FastAPI 422 error location. */
export function fieldName(err: FieldError): string {
  return err.loc.filter((p) => p !== "body").join(".");
}

/** The API's answer under the fields: the message and the field errors of a 422. */
function FormErrors({ error, fieldErrors }: { error?: string | null; fieldErrors: FieldError[] }) {
  const tx = useTx();
  if (!error && fieldErrors.length === 0) return null;
  return (
    <div role="alert" className="rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-type-small text-danger">
      {error && <p>{tx(error)}</p>}
      {fieldErrors.length > 0 && (
        <ul className="mt-1 list-disc pl-4">
          {fieldErrors.map((f, i) => (
            <li key={i}>
              <span className="font-medium">{fieldName(f) || "form"}</span>: {tx(f.msg)}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function FormDrawer({
  open,
  onClose,
  title,
  onSubmit,
  children,
  submitLabel = "Save",
  busy = false,
  submitDisabled = false,
  dirty = false,
  error,
  fieldErrors = [],
  width = 480,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  onSubmit?: () => void;
  /** A function gets `ifClean`, for a choice in the form that would drop what was typed (another record). */
  children: React.ReactNode | ((ifClean: (go: () => void) => void) => React.ReactNode);
  submitLabel?: string;
  /** A save runs: nothing can be sent or closed. */
  busy?: boolean;
  /** The form cannot be sent yet (a reason too short); it can still be closed. */
  submitDisabled?: boolean;
  dirty?: boolean;
  error?: string | null;
  fieldErrors?: FieldError[];
  width?: number;
}) {
  const t = useT(MSG);
  const tx = useTx();
  const { ifClean, unsavedDialog } = useUnsavedClose(dirty, { saving: busy, open });
  const requestClose = () => {
    if (!busy) ifClean(onClose);
  };
  const submit = () => {
    if (!busy && !submitDisabled) (onSubmit ?? requestClose)();
  };
  return (
    <>
    <Drawer
      open={open}
      onClose={requestClose}
      title={tx(title)}
      width={width}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={requestClose} disabled={busy}>
            {t("Cancel")}
          </Button>
          <Button variant="primary" onClick={submit} disabled={busy || submitDisabled}>
            {busy ? t("Saving…") : submitLabel}
          </Button>
        </div>
      }
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        className="flex flex-col gap-4 font-sans"
      >
        {typeof children === "function" ? children(ifClean) : children}
        <FormErrors error={error} fieldErrors={fieldErrors} />
        {/* Enter in a field submits; the footer Save button calls onSubmit directly (it sits outside the form). */}
        <button type="submit" hidden aria-hidden="true" tabIndex={-1} />
      </form>
    </Drawer>
    {unsavedDialog}
    </>
  );
}
