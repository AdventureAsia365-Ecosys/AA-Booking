"use client";
// app/(staff)/suppliers/_parts/SupplierListFields.tsx — AA-1430 (bk-100): the real DMC list fields of a supplier
// (countries served, contact source and stage, specialties, a second contact channel, a document link) and its hidden
// state. `DmcListFacts` shows them on the Profile tab; `useDmcListFields` is the matching part of the add / edit form;
// `HideButton` hides an old supplier (it leaves every picker, keeps its history, is never deleted), optionally naming
// the supplier that replaces it, or shows a hidden one again. The source and stage choices are an administrator's data
// (GET /booking/supplier-profile-options). The API checks every field again.

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { EyeOff, Eye } from "lucide-react";
import { suppliersApi, type SupplierBody, type SupplierDetail } from "@/lib/api/suppliers";
import { Button, Drawer, Field, Input, Section, Select, useToast } from "@/ui";
import { Fact, FactGrid } from "@/app/(staff)/_parts/DetailHeader";
import { inputCls } from "@/app/(staff)/_parts/FormField";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { OptionItems, useProfileOptions } from "./SupplierLegalTerms";
import { supplierHref } from "./shared";
import { MSG } from "./SupplierListFields.messages";

const splitList = (v: string, upper = false) =>
  v
    .split(/[,;]/)
    .map((x) => (upper ? x.trim().toUpperCase() : x.trim()))
    .filter(Boolean);

export function DmcListFacts({ s }: { s: SupplierDetail }) {
  const t = useT(MSG);
  const { label } = useProfileOptions();
  return (
    <Section title={t("DMC list")}>
      {s.hidden_at && (
        <p className="mb-3 rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-type-small text-body" data-testid="supplier-hidden">
          {t("Hidden: left out of every picker, history kept.")} {s.hidden_reason}
          {s.merged_into_code && (
            <>
              {" "}
              {t("Replaced by")}{" "}
              <Link className="text-accent-deep hover:underline" href={supplierHref({ code: s.merged_into_code })}>
                {s.merged_into_code}
              </Link>
            </>
          )}
        </p>
      )}
      <FactGrid>
        <Fact label={t("Countries served")}>{s.countries_served?.length ? s.countries_served.join(", ") : "—"}</Fact>
        <Fact label={t("Contact source")}>
          {label("lead_source", s.lead_source)}
          {s.lead_source_note ? ` · ${s.lead_source_note}` : ""}
        </Fact>
        <Fact label={t("Contact stage")}>{label("contact_stage", s.contact_stage)}</Fact>
        <Fact label={t("Specialties")}>{s.specialties?.length ? s.specialties.join(", ") : "—"}</Fact>
        <Fact label={t("Second channel")}>{s.contact_channel2 ?? "—"}</Fact>
        <Fact label={t("Documents")}>
          {s.document_url ? (
            <a className="break-all text-accent-deep hover:underline" href={s.document_url} target="_blank" rel="noreferrer noopener">
              {s.document_url}
            </a>
          ) : (
            "—"
          )}
        </Fact>
      </FactGrid>
    </Section>
  );
}

type DmcDraft = Record<"served" | "source" | "sourceNote" | "stage" | "specialties" | "channel2" | "docUrl", string>;

const text = (v: string | null | undefined) => v ?? "";
const joined = (v: string[] | undefined) => (v ?? []).join(", ");
const orNull = (v: string) => v.trim() || null;

function initialDraft(s?: SupplierDetail): DmcDraft {
  const src: Partial<SupplierDetail> = s ?? {};
  return {
    served: joined(src.countries_served),
    source: text(src.lead_source),
    sourceNote: text(src.lead_source_note),
    stage: text(src.contact_stage),
    specialties: joined(src.specialties),
    channel2: text(src.contact_channel2),
    docUrl: text(src.document_url),
  };
}

function draftBody(d: DmcDraft): SupplierBody {
  return {
    countries_served: splitList(d.served, true),
    lead_source: orNull(d.source),
    lead_source_note: orNull(d.sourceNote),
    contact_stage: orNull(d.stage),
    specialties: splitList(d.specialties),
    contact_channel2: orNull(d.channel2),
    document_url: orNull(d.docUrl),
  };
}

/** The form part: state, the section to render and the body fields to send. */
export function useDmcListFields(s?: SupplierDetail): { section: React.ReactNode; body: () => SupplierBody } {
  const t = useT(MSG);
  const [d, setD] = useState<DmcDraft>(() => initialDraft(s));
  const set = (k: keyof DmcDraft) => (e: { target: { value: string } }) => setD((cur) => ({ ...cur, [k]: e.target.value }));

  const section = (
    <Section title={t("DMC list")} description={t("Where the contact came from, how far the talks went and what the DMC sells.")}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("Countries served")} hint={t("ISO codes, comma between them (e.g. VN, LA, KH)")}>
          <Input className={inputCls} maxLength={400} value={d.served} onChange={set("served")} />
        </Field>
        <Field label={t("Specialties")} hint={t("Comma between them")}>
          <Input className={inputCls} maxLength={1300} value={d.specialties} onChange={set("specialties")} />
        </Field>
        <Field label={t("Contact source")}>
          <Select className={inputCls} value={d.source} onChange={set("source")}>
            <option value="">{t("Not recorded")}</option>
            <OptionItems kind="lead_source" value={d.source} />
          </Select>
        </Field>
        <Field label={t("Source note")}>
          <Input className={inputCls} maxLength={200} value={d.sourceNote} onChange={set("sourceNote")} placeholder={t("e.g. the fair and the stand")} />
        </Field>
        <Field label={t("Contact stage")}>
          <Select className={inputCls} value={d.stage} onChange={set("stage")}>
            <option value="">{t("Not recorded")}</option>
            <OptionItems kind="contact_stage" value={d.stage} />
          </Select>
        </Field>
        <Field label={t("Second channel")}>
          <Input className={inputCls} maxLength={200} value={d.channel2} onChange={set("channel2")} placeholder={t("e.g. a messaging app and its handle")} />
        </Field>
        <Field label={t("Document link")} className="sm:col-span-2">
          <Input className={inputCls} type="url" maxLength={2000} value={d.docUrl} onChange={set("docUrl")} placeholder="https://" />
        </Field>
      </div>
    </Section>
  );
  return { section, body: () => draftBody(d) };
}

/** Hide an old supplier (with the reason and, optionally, the code of the supplier that replaces it) or show it again. */
export function HideButton({ s }: { s: SupplierDetail }) {
  const t = useT(MSG);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [replacement, setReplacement] = useState("");
  const done = () => {
    qc.invalidateQueries({ queryKey: ["suppliers"] });
    qc.invalidateQueries({ queryKey: ["supplier"] });
  };
  const hide = useMutation({
    mutationFn: () => suppliersApi.hide(s.code, reason.trim(), replacement.trim().toUpperCase() || undefined),
    onSuccess: () => {
      done();
      setOpen(false);
      toast.success(t("{0} is hidden. Its history stays.", s.company_name));
    },
  });
  const unhide = useMutation({
    mutationFn: () => suppliersApi.unhide(s.code),
    onSuccess: () => {
      done();
      toast.success(t("{0} is shown again.", s.company_name));
    },
  });
  if (s.hidden_at) {
    return (
      <Button variant="secondary" disabled={unhide.isPending} onClick={() => unhide.mutate()}>
        <Eye size={14} /> {t("Show again")}
      </Button>
    );
  }
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        <EyeOff size={14} /> {t("Hide")}
      </Button>
      {open && (
        <Drawer
          open
          onClose={() => !hide.isPending && setOpen(false)}
          title={t("Hide supplier")}
          width={520}
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setOpen(false)} disabled={hide.isPending}>
                {t("Cancel")}
              </Button>
              <Button variant="primary" disabled={!reason.trim() || hide.isPending} onClick={() => hide.mutate()}>
                {t("Hide")}
              </Button>
            </div>
          }
        >
          <div className="flex min-w-0 flex-col gap-4" data-testid="supplier-hide-drawer">
            <p className="text-type-small text-muted">
              {t("A hidden supplier leaves every picker. Its tours, bookings, bills and history stay, and it is never deleted.")}
            </p>
            <Field label={t("Reason")}>
              <Input className={inputCls} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder={t("e.g. replaced by the 2026 DMC list")} />
            </Field>
            <Field label={t("Replaced by (supplier code, optional)")}>
              <Input className={inputCls} maxLength={64} value={replacement} onChange={(e) => setReplacement(e.target.value)} placeholder="SUP-000123" />
            </Field>
            {hide.error && (
              <p className="rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-type-small text-body" role="alert">
                {tx((hide.error as Error).message)}
              </p>
            )}
          </div>
        </Drawer>
      )}
    </>
  );
}
