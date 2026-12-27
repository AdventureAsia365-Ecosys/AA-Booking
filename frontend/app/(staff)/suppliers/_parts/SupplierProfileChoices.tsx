"use client";
// app/(staff)/suppliers/_parts/SupplierProfileChoices.tsx — AA-1158 part 2 (review S289): the choices of the supplier
// profile (contact roles, payment terms bases and methods) are data an administrator edits (staff.admin, like the role
// editor), not code lists. GET / POST / PATCH /booking/supplier-profile-options: add a choice (its code never changes),
// edit its English and Vietnamese labels and its order, retire it (suppliers that hold it keep it) or turn it on again.
// Every change is in the audit log. Opened from the supplier list ("Profile choices").
// AA-1484: a label or an order changed and not saved, or a new choice typed and not added, asks before the drawer
// closes; it does not close while a write runs.

import { useCallback, useState } from "react";
import { useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import {
  profileOptionsApi,
  type NewProfileOption,
  type ProfileOption,
  type ProfileOptionChange,
  type ProfileOptionKind,
  type ProfileOptions,
} from "@/lib/api/suppliers";
import { Button, Drawer, Input, Section, Switch, useToast, useUnsavedClose } from "@/ui";
import { useChangedSections, useReportChanged } from "@/ui/booking/useChanged";
import { inputCls } from "@/app/(staff)/_parts/FormField";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { PROFILE_OPTIONS_KEY } from "./SupplierLegalTerms";
import { supplierError } from "./shared";
import { MSG } from "./SupplierProfileChoices.messages";

// AA-1362 (bk-086): payment terms live on each supplier contract; the two payment lists only feed the supplier pack.
const PACK_ONLY =
  "Payment terms are set on each supplier contract. This list only feeds the supplier pack template and import: a basis the import cannot turn into contract terms asks for the Terms sheet, and a method is not stored.";
const KINDS: {
  kind: ProfileOptionKind;
  title: "Contact roles" | "Payment bases" | "Payment methods" | "Contact sources" | "Contact stages";
  note?: typeof PACK_ONLY;
}[] = [
  { kind: "contact_role", title: "Contact roles" },
  { kind: "terms_basis", title: "Payment bases", note: PACK_ONLY },
  { kind: "terms_method", title: "Payment methods", note: PACK_ONLY },
  { kind: "lead_source", title: "Contact sources" },
  { kind: "contact_stage", title: "Contact stages" },
];

export function SupplierProfileChoices({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT(MSG);
  const q = useQuery({ queryKey: PROFILE_OPTIONS_KEY, queryFn: profileOptionsApi.list, enabled: open });
  const { anyChanged, reportSection } = useChangedSections();
  const { ifClean, unsavedDialog } = useUnsavedClose(anyChanged, { open });
  const busy = useIsMutating({ mutationKey: CHOICE_WRITE }) > 0;
  const close = () => {
    if (!busy) ifClean(onClose);
  };
  return (
    <>
    <Drawer open={open} onClose={close} title={t("Supplier profile choices")} width={640}>
      <div className="flex flex-col gap-5">
        <p className="text-type-small text-muted">
          {t("The choices offered on every supplier's profile. A code never changes; a retired choice stays on the suppliers that hold it and is not offered again.")}
        </p>
        {q.isLoading && <p className="text-type-small text-muted">{t("Loading the choices")}</p>}
        {KINDS.map(({ kind, title, note }) => (
          <Section key={kind} title={t(title)}>
            {note && <p className="mb-2 text-type-caption text-muted">{t(note)}</p>}
            <ul className="flex flex-col gap-2">
              {(q.data?.kinds[kind] ?? []).map((o) => (
                <ChoiceRow key={o.code} option={o} report={reportSection} />
              ))}
            </ul>
            <AddChoice kind={kind} report={reportSection} />
          </Section>
        ))}
      </div>
    </Drawer>
    {unsavedDialog}
    </>
  );
}

/** Every write of the drawer: it does not close while one runs. */
const CHOICE_WRITE = ["supplier-profile-options", "write"];

type Report = (key: string, changed: boolean) => void;

type Choices = { kinds: ProfileOptions };

function withOption(old: Choices, saved: ProfileOption): Choices {
  const rows = (old.kinds[saved.kind] ?? []).map((o) => (o.code === saved.code ? saved : o));
  return { kinds: { ...old.kinds, [saved.kind]: rows } };
}

function useChoiceWrite<V>(fn: (v: V) => Promise<ProfileOption>, done: string, after?: () => void) {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationKey: CHOICE_WRITE,
    mutationFn: fn,
    onSuccess: (saved) => {
      toast.success(done);
      // The saved row at once: until the reload answers, its new label would still count as not saved.
      qc.setQueryData<Choices>(PROFILE_OPTIONS_KEY, (old) => old && withOption(old, saved));
      qc.invalidateQueries({ queryKey: PROFILE_OPTIONS_KEY });
      after?.();
    },
  });
}

function ChoiceRow({ option: o, report }: { option: ProfileOption; report: Report }) {
  const t = useT(MSG);
  const tx = useTx();
  // What was typed; a field left alone follows the stored value.
  const [typed, setTyped] = useState<{ en?: string; vi?: string; pos?: string }>({});
  const { en, vi, pos } = { en: o.label_en, vi: o.label_vi, pos: String(o.position), ...typed };
  const save = useChoiceWrite((body: ProfileOptionChange) => profileOptionsApi.change(o.kind, o.code, body), t("Choice saved"));
  // Compared as they are sent, so a trailing space is not a change.
  const changed = en.trim() !== o.label_en.trim() || vi.trim() !== o.label_vi.trim() || Number(pos) !== o.position;
  useReportChanged(changed, useCallback((c: boolean) => report(`${o.kind}:${o.code}`, c), [report, o.kind, o.code]));
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-line bg-card px-3 py-2 text-type-small">
      <div className="grid gap-2 sm:grid-cols-[110px_minmax(0,1fr)_minmax(0,1fr)_70px]">
        <code className="self-center truncate text-muted">{o.code}</code>
        <Input className={inputCls} aria-label={t("English label")} maxLength={80} value={en} onChange={(e) => setTyped((cur) => ({ ...cur, en: e.target.value }))} />
        <Input className={inputCls} aria-label={t("Vietnamese label")} maxLength={80} value={vi} onChange={(e) => setTyped((cur) => ({ ...cur, vi: e.target.value }))} />
        <Input className={inputCls} aria-label={t("Order")} type="number" min={1} max={999} value={pos} onChange={(e) => setTyped((cur) => ({ ...cur, pos: e.target.value }))} />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Switch label={t("Offered")} checked={o.active} disabled={save.isPending} onChange={(active) => save.mutate({ active })} />
        <span className="text-muted">{o.active ? t("Offered") : t("Retired")}</span>
        {changed && (
          <Button size="sm" variant="primary" disabled={save.isPending} onClick={() => save.mutate({ label_en: en.trim(), label_vi: vi.trim(), position: Number(pos) })}>
            {t("Save")}
          </Button>
        )}
        {save.isError && <span role="alert" className="text-danger">{tx(supplierError(save.error))}</span>}
      </div>
    </li>
  );
}

const BLANK = { code: "", label_en: "", label_vi: "" };

function AddChoice({ kind, report }: { kind: ProfileOptionKind; report: Report }) {
  const t = useT(MSG);
  const tx = useTx();
  const [form, setForm] = useState(BLANK);
  const add = useChoiceWrite((body: NewProfileOption) => profileOptionsApi.add(body), t("Choice added"), () => setForm(BLANK));
  const set = (k: keyof typeof BLANK) => (e: React.ChangeEvent<HTMLInputElement>) => setForm((cur) => ({ ...cur, [k]: e.target.value }));
  const changed = [form.code, form.label_en, form.label_vi].some((v) => v.trim() !== "");
  useReportChanged(changed, useCallback((c: boolean) => report(`new:${kind}`, c), [report, kind]));
  const ready = form.code.trim() && form.label_en.trim() && form.label_vi.trim();
  return (
    <div className="mt-3 flex flex-col gap-2">
      <div className="grid gap-2 sm:grid-cols-[110px_minmax(0,1fr)_minmax(0,1fr)_auto]">
        <Input className={inputCls} aria-label={t("New code")} placeholder={t("code")} maxLength={40} value={form.code} onChange={set("code")} />
        <Input className={inputCls} aria-label={t("English label")} placeholder={t("English label")} maxLength={80} value={form.label_en} onChange={set("label_en")} />
        <Input className={inputCls} aria-label={t("Vietnamese label")} placeholder={t("Vietnamese label")} maxLength={80} value={form.label_vi} onChange={set("label_vi")} />
        <Button size="sm" variant="secondary" disabled={!ready || add.isPending} onClick={() => add.mutate({ kind, code: form.code.trim(), label_en: form.label_en.trim(), label_vi: form.label_vi.trim() })}>
          <Plus size={14} /> {t("Add")}
        </Button>
      </div>
      {add.isError && <p role="alert" className="text-type-small text-danger">{tx(supplierError(add.error))}</p>}
    </div>
  );
}
