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

/** The form part: state, the section to render and the body fields to send. */
export function useDmcListFields(s?: SupplierDetail): { section: React.ReactNode; body: () => SupplierBody } {
  const t = useT(MSG);
  const [served, setServed] = useState((s?.countries_served ?? []).join(", "));
  const [source, setSource] = useState(s?.lead_source ?? "");
  const [sourceNote, setSourceNote] = useState(s?.lead_source_note ?? "");
  const [stage, setStage] = useState(s?.contact_stage ?? "");
  const [specialties, setSpecialties] = useState((s?.specialties ?? []).join(", "));
  const [channel2, setChannel2] = useState(s?.contact_channel2 ?? "");
  const [docUrl, setDocUrl] = useState(s?.document_url ?? "");

  const section = (
    <Section title={t("DMC list")} description={t("Where the contact came from, how far the talks went and what the DMC sells.")}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("Countries served")} hint={t("ISO codes, comma between them (e.g. VN, LA, KH)")}>
          <Input className={inputCls} maxLength={400} value={served} onChange={(e) => setServed(e.target.value)} />
        </Field>
        <Field label={t("Specialties")} hint={t("Comma between them")}>
          <Input className={inputCls} maxLength={1300} value={specialties} onChange={(e) => setSpecialties(e.target.value)} />
        </Field>
        <Field label={t("Contact source")}>
          <Select className={inputCls} value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">{t("Not recorded")}</option>
            <OptionItems kind="lead_source" value={source} />
          </Select>
        </Field>
        <Field label={t("Source note")}>
          <Input className={inputCls} maxLength={200} value={sourceNote} onChange={(e) => setSourceNote(e.target.value)} placeholder={t("e.g. the fair and the stand")} />
        </Field>
        <Field label={t("Contact stage")}>
          <Select className={inputCls} value={stage} onChange={(e) => setStage(e.target.value)}>
            <option value="">{t("Not recorded")}</option>
            <OptionItems kind="contact_stage" value={stage} />
          </Select>
        </Field>
        <Field label={t("Second channel")}>
          <Input className={inputCls} maxLength={200} value={channel2} onChange={(e) => setChannel2(e.target.value)} placeholder={t("e.g. a messaging app and its handle")} />
        </Field>
        <Field label={t("Document link")} className="sm:col-span-2">
          <Input className={inputCls} type="url" maxLength={2000} value={docUrl} onChange={(e) => setDocUrl(e.target.value)} placeholder="https://" />
        </Field>
      </div>
    </Section>
  );
  const body = (): SupplierBody => ({
    countries_served: splitList(served, true),
    lead_source: source || null,
    lead_source_note: sourceNote.trim() || null,
    contact_stage: stage || null,
    specialties: splitList(specialties),
    contact_channel2: channel2.trim() || null,
    document_url: docUrl.trim() || null,
  });
  return { section, body };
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
