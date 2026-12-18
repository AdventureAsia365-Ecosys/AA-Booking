"use client";
// app/(staff)/suppliers/_parts/DmcListConfirm.tsx — AA-1430 (tech lead 18/12): the confirmation dialog before a DMC list
// is applied. Each matched supplier shows its old -> new table with a checkbox per field, "Update all" and "Skip"; a
// stored value is replaced only when its box is ticked. Each possible duplicate asks: decide later (skipped), create a
// new supplier, or the same as one of the candidates. Nothing is merged on its own. Choices: lib/dmcList.ts.

import type { Dispatch, SetStateAction } from "react";
import type { ListDiff, ListRow } from "@/lib/api/supplierList";
import type { Choices, RowChoice } from "@/lib/dmcList";
import { Button, Checkbox, LightTable, Modal, Pill, Radio, type LightColumn } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./DmcListDrawer.messages";

// The English labels of the import's fields (rendered through the phrasebook).
const FIELD_LABEL: Record<string, string> = {
  website: "Website",
  internal_notes: "Notes",
  contact_name: "Contact name",
  contact_title: "Contact title",
  contact_email: "Contact email",
  contact_phone: "Contact phone",
  country_code: "Country",
  countries_served: "Countries served",
  categories: "Categories",
  lead_source: "Source",
  lead_source_note: "Source note",
  contact_stage: "Stage",
  specialties: "Specialties",
  contact_channel2: "Second channel",
  document_url: "Document link",
  tax_code: "Tax code",
  legal_entity: "Legal entity",
};
const KIND_LABEL: Record<ListDiff["kind"], string> = { fill: "Fills an empty field", add: "Adds items", replace: "Replaces the stored value" };

function shown(value: ListDiff["old"]): string {
  if (value === null || value === undefined || value === "") return "—";
  return Array.isArray(value) ? value.join(", ") || "—" : value;
}

type SetChoices = Dispatch<SetStateAction<Choices>>;

function update(set: SetChoices, row: number, patch: Partial<RowChoice>) {
  set((prev) => ({ ...prev, [row]: { ...prev[row], ...patch } }));
}

function MatchedBlock({ row, choice, setChoices }: { row: ListRow; choice: RowChoice; setChoices: SetChoices }) {
  const t = useT(MSG);
  const tx = useTx();
  const toggle = (field: string, on: boolean) =>
    update(setChoices, row.row, { fields: on ? [...choice.fields, field] : choice.fields.filter((f) => f !== field) });
  const columns: LightColumn<ListDiff>[] = [
    {
      id: "pick",
      header: t("Update"),
      width: "minmax(0,0.6fr)",
      cell: (d) => (
        <Checkbox
          aria-label={t("Update {0}", tx(FIELD_LABEL[d.field] ?? d.field))}
          checked={!choice.skip && choice.fields.includes(d.field)}
          disabled={choice.skip}
          onChange={(e) => toggle(d.field, e.target.checked)}
        />
      ),
    },
    {
      id: "field",
      header: t("Field"),
      width: "minmax(0,1.4fr)",
      cell: (d) => (
        <span className="flex min-w-0 flex-col">
          <span className="font-medium text-ink">{tx(FIELD_LABEL[d.field] ?? d.field)}</span>
          <span className="text-xs text-muted">{tx(KIND_LABEL[d.kind])}</span>
        </span>
      ),
    },
    { id: "old", header: t("Now"), width: "minmax(0,2fr)", cell: (d) => <span className="break-words text-muted">{shown(d.old)}</span> },
    { id: "new", header: t("From the list"), width: "minmax(0,2fr)", cell: (d) => <span className="break-words text-ink">{shown(d.new)}</span> },
  ];
  return (
    <section className="flex min-w-0 flex-col gap-2 rounded-md border border-line p-3" data-testid={`dmc-confirm-row-${row.row}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 break-words text-type-small font-medium text-ink">
          {t("Row {0}: {1} → {2}", row.row, row.company_name ?? "—", row.supplier_code ?? "—")}
        </span>
        <span className="flex gap-2">
          <Button size="sm" variant="secondary" disabled={choice.skip} onClick={() => update(setChoices, row.row, { fields: row.diff.map((d) => d.field) })}>
            {t("Update all")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => update(setChoices, row.row, { skip: !choice.skip })}>
            {choice.skip ? t("Include again") : t("Skip")}
          </Button>
        </span>
      </div>
      {choice.skip ? <Pill tone="neutral">{t("Skipped: this supplier stays as it is")}</Pill> : null}
      <LightTable rows={row.diff} columns={columns} rowKey={(d) => d.field} label={t("Changes of row {0}", row.row)} />
    </section>
  );
}

function DuplicateBlock({ row, choice, setChoices }: { row: ListRow; choice: RowChoice; setChoices: SetChoices }) {
  const t = useT(MSG);
  const name = `dmc-dup-${row.row}`;
  const pick = (match: string) => update(setChoices, row.row, { match });
  return (
    <section className="flex min-w-0 flex-col gap-2 rounded-md border border-warning-border p-3" data-testid={`dmc-confirm-row-${row.row}`}>
      <span className="min-w-0 break-words text-type-small font-medium text-ink">
        {t("Row {0}: {1} may already be a supplier", row.row, row.company_name ?? "—")}
      </span>
      <Radio name={name} label={t("Decide later (this row is skipped)")} checked={choice.match === ""} onChange={() => pick("")} />
      <Radio name={name} label={t("Create a new supplier")} checked={choice.match === "new"} onChange={() => pick("new")} />
      {row.candidates.map((c) => (
        <Radio
          key={c.code}
          name={name}
          label={t("Same as {0} {1} ({2} % alike)", c.code, c.company_name, c.similarity)}
          checked={choice.match === c.code}
          onChange={() => pick(c.code)}
        />
      ))}
    </section>
  );
}

export function DmcListConfirm({
  rows,
  choices,
  setChoices,
  busy,
  onCancel,
  onConfirm,
}: {
  rows: ListRow[];
  choices: Choices;
  setChoices: SetChoices;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const t = useT(MSG);
  return (
    <Modal
      open
      onClose={() => !busy && onCancel()}
      title={t("Confirm the changes")}
      width={760}
      pinFooter
      moreLabel={t("More below")}
      testId="dmc-list-confirm"
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onCancel} disabled={busy}>
            {t("Back")}
          </Button>
          <Button variant="primary" onClick={onConfirm} disabled={busy}>
            {busy ? t("Working…") : t("Apply")}
          </Button>
        </div>
      }
    >
      <div className="flex min-w-0 flex-col gap-3">
        <p className="text-type-small text-muted">
          {t("Tick the fields to update. A stored value is replaced only when its box is ticked; a blank cell never clears one. A possible duplicate is never merged on its own: choose a supplier or create a new one.")}
        </p>
        {rows.map((r) =>
          r.status === "possible_duplicate" ? (
            <DuplicateBlock key={r.row} row={r} choice={choices[r.row]} setChoices={setChoices} />
          ) : (
            <MatchedBlock key={r.row} row={r} choice={choices[r.row]} setChoices={setChoices} />
          ),
        )}
      </div>
    </Modal>
  );
}
