"use client";
// app/(staff)/cases/[code]/proposals/[n]/ItemDrawer.tsx
// AA-683 — add / edit one proposal item (UI spec §4.8, C7 "slot edit form"): title, day range, staff note
// and the attached CIS tour (read-only; detach only). The item is a commercial label written for this one
// customer; CIS day text is never copied into it (ADR 0004 O7). Edits stay in the builder until Save.
// AA-823: the item may book a hotel room type or a service (bk-010); saved without a net cost line, it takes the
// supplier rate in force on its first day as its net.

import { useState } from "react";
import { Unlink, X } from "lucide-react";
import { Input, Textarea, FormDrawer, FromCisTag, IconButton, LinkButton } from "@/ui";
import { MAX_DAY, NOTES_MAX, TITLE_MAX, validateItem, type DraftItem } from "@/lib/proposalDraft";
import { SupplyPicker } from "./SupplyPicker";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./ItemDrawer.messages";

export type ItemDraftFields = Pick<DraftItem, "title" | "day_from" | "day_to" | "notes" | "source_tour_id" | "supply">;

const inputCls = "w-full";

export function ItemDrawer({
  open,
  initial,
  isNew,
  onClose,
  onApply,
}: {
  open: boolean;
  initial: ItemDraftFields;
  isNew: boolean;
  onClose: () => void;
  onApply: (fields: ItemDraftFields) => void;
}) {
  // Remount per opening so the form starts from `initial`.
  return open ? <ItemForm initial={initial} isNew={isNew} onClose={onClose} onApply={onApply} /> : null;
}

function ItemForm({
  initial,
  isNew,
  onClose,
  onApply,
}: {
  initial: ItemDraftFields;
  isNew: boolean;
  onClose: () => void;
  onApply: (fields: ItemDraftFields) => void;
}) {
  const t = useT(MSG);
  const tx = useTx();
  const [title, setTitle] = useState(initial.title);
  const [from, setFrom] = useState(String(initial.day_from));
  const [to, setTo] = useState(String(initial.day_to));
  const [notes, setNotes] = useState(initial.notes);
  const [tour, setTour] = useState(initial.source_tour_id);
  const [supply, setSupply] = useState(initial.supply ?? null);
  const [touched, setTouched] = useState(false);

  const fields: ItemDraftFields = { title, day_from: Number(from), day_to: Number(to), notes, source_tour_id: tour, supply };
  const errors = validateItem(fields);
  const dirty =
    title !== initial.title ||
    from !== String(initial.day_from) ||
    to !== String(initial.day_to) ||
    notes !== initial.notes ||
    tour !== initial.source_tour_id ||
    (supply?.id ?? null) !== (initial.supply?.id ?? null);

  return (
    <FormDrawer
      open
      onClose={onClose}
      title={isNew ? t("Add item") : t("Edit item")}
      submitLabel={isNew ? t("Add item") : t("Apply")}
      dirty={dirty}
      onSubmit={() => {
        setTouched(true);
        if (Object.keys(errors).length) return;
        onApply({ ...fields, title: title.trim() });
      }}
    >
      <label className="flex flex-col gap-1.5">
        <span className="text-type-small font-medium text-ink">
          {t("Title")} <span className="text-danger">*</span>
        </span>
        <Input autoFocus value={title} maxLength={TITLE_MAX} onChange={(e) => setTitle(e.target.value)} placeholder={t("e.g. Hanoi city walk and street food evening")} className={inputCls} />
        {touched && errors.title && <span className="text-xs text-danger">{tx(errors.title)}</span>}
      </label>
      <div className="grid grid-cols-2 gap-3">
        <label className="flex flex-col gap-1.5">
          <span className="text-type-small font-medium text-ink">{t("From day")}</span>
          <Input type="number" min={1} max={MAX_DAY} value={from} onChange={(e) => setFrom(e.target.value)} className={inputCls} />
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-type-small font-medium text-ink">{t("To day")}</span>
          <Input type="number" min={1} max={MAX_DAY} value={to} onChange={(e) => setTo(e.target.value)} className={inputCls} />
        </label>
        {touched && errors.days && <span className="col-span-2 text-xs text-danger">{errors.days}</span>}
        <span className="col-span-2 text-xs text-muted">{t("An item can span several days, e.g. a 3-day trek on days 4–6.")}</span>
      </div>
      <label className="flex flex-col gap-1.5">
        <span className="text-type-small font-medium text-ink">{t("Note to the customer")}</span>
        <Textarea
          value={notes}
          rows={5}
          maxLength={NOTES_MAX}
          onChange={(e) => setNotes(e.target.value)}
          placeholder={t("Pick-up time, room note, what is arranged for this customer. Tour descriptions come from CIS.")}
          className="w-full"
        />
        <span className="text-right text-xs text-muted2">
          {notes.length} / {NOTES_MAX}
        </span>
      </label>
      <div className="flex flex-col gap-1.5">
        <span className="text-type-small font-medium text-ink">{t("Hotel room or service")}</span>
        {supply ? (
          <div className="flex items-center justify-between gap-2 rounded-md border border-line bg-panel px-3 py-2">
            <span className="min-w-0 text-type-small text-body">
              <span className="font-medium text-ink">{supply.kind === "room_type" ? t("Room") : t("Service")}</span> · {tx(supply.label)}{" "}
              <span className="font-mono text-xs text-muted">{supply.code}</span>
              {!supply.active && <span className="ml-1 text-xs text-warning">{t("(inactive)")}</span>}
            </span>
            <IconButton variant="plain" size="xs" tone="danger" onClick={() => setSupply(null)} label={t("Remove the room or service")}>
              <X size={14} />
            </IconButton>
          </div>
        ) : (
          <SupplyPicker onPick={(o) => setSupply({ kind: o.kind, id: o.id, code: o.code, label: o.label, active: true })} />
        )}
        <span className="text-xs text-muted">
          {t("Optional. With no net cost line, saving takes the supplier's rate in force on the item's first day. Picking another room or service drops the lines taken from the previous one's rate.")}
        </span>
      </div>
      <div className="flex flex-col gap-1.5">
        <span className="text-type-small font-medium text-ink">{t("CIS tour")}</span>
        {tour ? (
          <div className="flex items-center justify-between gap-2 rounded-md border border-line bg-panel px-3 py-2">
            <span className="flex min-w-0 items-center gap-2 text-type-small text-body">
              <FromCisTag /> <span className="truncate font-mono text-xs">{tour}</span>
            </span>
            <LinkButton tone="muted" size="sm" onClick={() => setTour(null)} style={{ gap: 4 }}>
              <Unlink size={13} /> {t("Detach")}
            </LinkButton>
          </div>
        ) : (
          <p className="text-xs text-muted">
            {t("No CIS tour attached. Picking a tour from the CIS catalog arrives with the catalog endpoint (GET /booking/catalog/tours).")}
          </p>
        )}
      </div>
    </FormDrawer>
  );
}
