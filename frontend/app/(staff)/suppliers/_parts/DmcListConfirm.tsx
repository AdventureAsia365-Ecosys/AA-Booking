"use client";
// app/(staff)/suppliers/_parts/DmcListConfirm.tsx — AA-1430 (tech lead 18/12): the confirmation dialog, always shown
// before a DMC list is applied. It lists the new suppliers, each matched supplier with its old -> new table (a checkbox
// per field, "Update all", "Skip"; a stored value is replaced only when its box is ticked), the suppliers each row hides
// or re-points, and each possible duplicate (decide later = skipped, create new, or the same as a candidate; a hidden
// one is shown again). Nothing is merged on its own. Choices: lib/dmcList.ts.

import type { Dispatch, SetStateAction } from "react";
import type { ListDiff, ListRow } from "@/lib/api/supplierList";
import { withNames, type Choices, type RowChoice } from "@/lib/dmcList";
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
  address: "Address",
  region: "Region",
  postal_code: "Postal code",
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

function HidesLine({ row }: { row: ListRow }) {
  const t = useT(MSG);
  if (!row.replaces.length && !row.repoints.length) return null;
  return (
    <span className="break-words text-xs text-muted">
      {[row.replaces.length ? t("hides {0}", withNames(row, row.replaces)) : null, row.repoints.length ? t("re-points {0}", withNames(row, row.repoints)) : null]
        .filter(Boolean)
        .join(" · ")}
    </span>
  );
}

/** What the row states that has no field of its own: it goes to the supplier's notes. */
export function NoteLines({ row }: { row: ListRow }) {
  const t = useT(MSG);
  if (!row.note_lines.length) return null;
  return <span className="min-w-0 break-words text-xs text-muted">{t("Kept in the notes: {0}", row.note_lines.join(" · "))}</span>;
}

function NewBlock({ rows }: { rows: ListRow[] }) {
  const t = useT(MSG);
  if (!rows.length) return null;
  return (
    <section className="flex min-w-0 flex-col gap-1 rounded-md border border-line p-3" data-testid="dmc-confirm-new">
      <span className="text-type-small font-medium text-ink">{t("New suppliers (created pending activation): {0}", rows.length)}</span>
      {rows.map((r) => (
        <span key={r.row} className="flex min-w-0 flex-col">
          <span className="break-words text-type-small text-body">{t("Row {0}: {1}", r.row, r.company_name ?? "—")}</span>
          <NoteLines row={r} />
          <HidesLine row={r} />
        </span>
      ))}
    </section>
  );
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
    { id: "old", header: t("Now"), width: "minmax(0,2fr)", cell: (d) => <span className="whitespace-pre-line break-words text-muted">{shown(d.old)}</span> },
    { id: "new", header: t("From the list"), width: "minmax(0,2fr)", cell: (d) => <span className="whitespace-pre-line break-words text-ink">{shown(d.new)}</span> },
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
      <HidesLine row={row} />
      {choice.skip ? <Pill tone="neutral">{t("Skipped: this supplier stays as it is")}</Pill> : null}
      <LightTable rows={row.diff} columns={columns} rowKey={(d) => d.field} label={t("Changes of row {0}", row.row)} />
    </section>
  );
}

function DuplicateBlock({ row, choice, setChoices }: { row: ListRow; choice: RowChoice; setChoices: SetChoices }) {
  const t = useT(MSG);
  const tx = useTx();
  const name = `dmc-dup-${row.row}`;
  const pick = (match: string) => update(setChoices, row.row, { match });
  return (
    <section className="flex min-w-0 flex-col gap-2 rounded-md border border-warning-border p-3" data-testid={`dmc-confirm-row-${row.row}`}>
      <span className="min-w-0 break-words text-type-small font-medium text-ink">
        {t("Row {0}: {1} may already be a supplier", row.row, row.company_name ?? "—")}
      </span>
      <Radio name={name} label={t("Decide later (this row is skipped)")} checked={choice.match === ""} onChange={() => pick("")} />
      <Radio name={name} label={t("Create a new supplier")} checked={choice.match === "new"} disabled={row.create_blocked !== null} onChange={() => pick("new")} />
      {row.create_blocked !== null && <span className="min-w-0 break-words text-xs text-warning">{tx(row.create_blocked)}</span>}
      {row.candidates.map((c) => (
        <Radio
          key={c.code}
          name={name}
          label={c.hidden ? t("Same as {0} {1} (hidden: it is shown again)", c.code, c.company_name) : t("Same as {0} {1} ({2} % alike)", c.code, c.company_name, c.similarity)}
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
        {!rows.length && <p className="text-type-small text-body">{t("Nothing to change: apply records an empty import.")}</p>}
        <NewBlock rows={rows.filter((r) => r.status === "new")} />
        {rows.map((r) =>
          r.status === "possible_duplicate" ? (
            <DuplicateBlock key={r.row} row={r} choice={choices[r.row]} setChoices={setChoices} />
          ) : r.status === "matched" ? (
            <MatchedBlock key={r.row} row={r} choice={choices[r.row]} setChoices={setChoices} />
          ) : null,
        )}
      </div>
    </Modal>
  );
}
