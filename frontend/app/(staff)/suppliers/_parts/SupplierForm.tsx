"use client";
// app/(staff)/suppliers/_parts/SupplierForm.tsx — Add / Edit supplier (W2, AA-822; module spec 08 screens 2–3, with
// its conflicts applied): sections Basic information (name, categories — one or more of the six ADR 0005 types, Q20
// — website, internal notes), Contact, Location (street, CIS place typeahead, country, state / province, postal
// code). Only name and one category are required (08: postal code / state are unrealistic for BT / MN). Description
// is labelled "Internal notes" (08 conflict 2: never customer-facing). The API normalises and checks every field;
// its 409 / 422 show in the error band. Needs supply.write.
// AA-1324 (UI audit S300 §3.2): two columns on a desktop, a contents rail that ticks each section with nothing to fix,
// one action bar stuck to the bottom of the window ("N field(s) need attention"; an edit lists its changed fields), and
// Save focuses the first field in error. The rules are lib/supplierForm.ts. The kit has no `useKitForm` yet (UI audit
// §5.2 P6): this form keeps its state here and moves to it when the kit pattern lands.

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Circle, CircleAlert, CircleCheck } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { SUPPLIER_CATEGORIES, suppliersApi, type Supplier, type SupplierBody, type SupplierCategory, type SupplierDetail } from "@/lib/api/suppliers";
import { Input, Select, Textarea, Button, ChipButton, PageFrame, Section, fieldName, useCan, useToast } from "@/ui";
import { Field, textareaCls } from "@/app/(staff)/cases/_parts/fields";
import { useCountries } from "@/app/(staff)/cases/_parts/CountryPicker";
import { QueryError } from "@/app/(staff)/cases/_parts/QueryError";
import { inputCls } from "@/app/(staff)/_parts/FormField";
import { DestinationPicker, type PickedPlace } from "./DestinationPicker";
import { useLegalTermsFields } from "./SupplierLegalTerms";
import { useDmcListFields } from "./SupplierListFields";
import { CATEGORY_LABEL, supplierError, supplierHref } from "./shared";
import { SUPPLIER_FORM_SECTIONS, changedFields, sectionsWithErrors, supplierFormErrors, type SupplierFormField, type SupplierFormSection } from "@/lib/supplierForm";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./SupplierForm.messages";

type Text = Record<
  | "company_name"
  | "website"
  | "internal_notes"
  | "contact_name"
  | "contact_title"
  | "contact_email"
  | "contact_phone"
  | "address"
  | "region"
  | "postal_code"
  | "country_code",
  string
>;

function initialText(s?: SupplierDetail): Text {
  return {
    company_name: s?.company_name ?? "",
    website: s?.website ?? "",
    internal_notes: s?.internal_notes ?? "",
    contact_name: s?.contact_name ?? "",
    contact_title: s?.contact_title ?? "",
    contact_email: s?.contact_email ?? "",
    contact_phone: s?.contact_phone ?? "",
    address: s?.address ?? "",
    region: s?.region ?? "",
    postal_code: s?.postal_code ?? "",
    country_code: s?.country_code ?? "",
  };
}

/** The form's anchors (the contents rail links to them). */
const anchor = (k: SupplierFormSection) => `supplier-form-${k}`;
const FORM_ID = "supplier-form";

export function SupplierForm({ supplier }: { supplier?: SupplierDetail }) {
  const tr = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const toast = useToast();
  const qc = useQueryClient();
  const canWrite = useCan("supply.write");
  const countries = useCountries();
  const editing = !!supplier;

  const [text, setText] = useState<Text>(() => initialText(supplier));
  const [categories, setCategories] = useState<SupplierCategory[]>(supplier?.categories ?? []);
  const [place, setPlace] = useState<PickedPlace | null>(() =>
    supplier?.destination ? { ...supplier.destination } : null,
  );
  // The place id is kept even when the catalog could not resolve its name on load (destination null, id set).
  const [placeId, setPlaceId] = useState<string | null>(supplier?.destination_id ?? null);
  const [tried, setTried] = useState(false);
  const legalTerms = useLegalTermsFields(supplier); // AA-1158 part 2: legal entity, tax code, payment terms, contacts
  const dmcList = useDmcListFields(supplier); // AA-1430: countries served, contact source and stage, specialties
  const set = (k: keyof Text) => (v: string) => setText((t) => ({ ...t, [k]: v }));
  const errors = supplierFormErrors({ ...text, categories });
  const invalid = Object.keys(errors).length > 0;
  const formRef = useRef<HTMLFormElement>(null);
  const [focusTick, setFocusTick] = useState(0);
  // Save with errors: focus the first field in error (DOM order), the category chips included.
  useEffect(() => {
    if (focusTick === 0) return;
    const first = formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"], [data-invalid="true"] button');
    first?.focus();
  }, [focusTick]);

  const buildBody = (): SupplierBody => {
    const clean = (v: string) => v.trim() || null;
    return {
      company_name: text.company_name.trim(),
      categories,
      website: clean(text.website),
      internal_notes: clean(text.internal_notes),
      contact_name: clean(text.contact_name),
      contact_title: clean(text.contact_title),
      contact_email: clean(text.contact_email),
      contact_phone: clean(text.contact_phone),
      address: clean(text.address),
      region: clean(text.region),
      postal_code: clean(text.postal_code),
      destination_id: placeId,
      country_code: clean(text.country_code),
      ...legalTerms.body(),
      ...dmcList.body(),
    };
  };
  // The body as loaded (first render): an edit lists the fields that differ from it before Save.
  const [initialBody] = useState(buildBody);
  const changed = editing ? changedFields(initialBody as Record<string, unknown>, buildBody() as Record<string, unknown>) : [];

  const save = useMutation({
    mutationFn: (): Promise<Supplier> => {
      const body = buildBody();
      return editing ? suppliersApi.update(supplier.code, body) : suppliersApi.create(body);
    },
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: ["suppliers"] });
      qc.invalidateQueries({ queryKey: ["supplier"] });
      toast.success(editing ? tr("Changes to {0} saved.", s.company_name) : tr("Supplier {0} added ({1}).", s.company_name, s.code));
      router.push(supplierHref(s));
    },
  });

  function submit() {
    setTried(true);
    if (invalid) {
      setFocusTick((n) => n + 1);
      return;
    }
    if (save.isPending) return;
    save.mutate();
  }

  const back = editing ? supplierHref(supplier) : "/suppliers";
  const title = editing ? tr("Edit {0}", supplier.company_name) : tr("Add new supplier");
  const submitLabel = save.isPending ? tr("Saving…") : editing ? tr("Save changes") : tr("Save supplier");
  const show = (k: keyof typeof errors) => (tried ? (errors[k] ?? null) : null);

  if (!canWrite) {
    return (
      <PageFrame width="full">
        <QueryError error={new ApiError("forbidden", 403)} what={tr("editing suppliers")} />
      </PageFrame>
    );
  }

  const sectionLabel: Record<SupplierFormSection, string> = {
    basic: tr("Basic information"),
    contact: tr("Contact details"),
    dmc: tr("DMC list"),
    legal: tr("Legal and payment"),
    location: tr("Location"),
  };
  const fieldLabel: Record<SupplierFormField, string> = {
    company_name: tr("Supplier name"),
    categories: tr("Categories"),
    website: tr("Website"),
    internal_notes: tr("Internal notes"),
    contact_name: tr("Primary contact person"),
    contact_title: tr("Job title"),
    contact_email: tr("E-mail address"),
    contact_phone: tr("Phone number"),
    legal_entity: tr("Legal entity"),
    tax_code: tr("Tax code"),
    role_contacts: tr("Contacts by role"),
    address: tr("Street address"),
    destination_id: tr("City / place"),
    country_code: tr("Country"),
    region: tr("State / province"),
    postal_code: tr("Postal code"),
    countries_served: tr("Countries served"),
    lead_source: tr("Contact source"),
    lead_source_note: tr("Source note"),
    contact_stage: tr("Contact stage"),
    specialties: tr("Specialties"),
    contact_channel2: tr("Second channel"),
    document_url: tr("Document link"),
  };
  const errorSections = sectionsWithErrors(errors);
  const attention = Object.keys(errors).length;

  return (
    <PageFrame bleed>
      <div className="border-b border-line bg-bg px-4 py-4 sm:px-8">
        <div className="mx-auto flex max-w-[1180px] min-w-0 items-start gap-3">
          <Link href={back} aria-label={tr("Back")} className="grid h-8 w-8 shrink-0 place-items-center rounded-md border border-line bg-card text-muted hover:text-ink">
            <ArrowLeft size={16} />
          </Link>
          {/* UI audit S300: the edit title wraps instead of cutting a long supplier name. */}
          <h1 className="min-w-0 break-words font-display text-xl font-semibold text-ink">{tx(title)}</h1>
        </div>
      </div>

      <div className="mx-auto max-w-[1180px] px-4 py-6 sm:px-8 lg:grid lg:grid-cols-[200px_minmax(0,1fr)] lg:gap-8">
        <FormRail labels={sectionLabel} errorSections={errorSections} tried={tried} />
      <form
        id={FORM_ID}
        ref={formRef}
        className="flex min-w-0 max-w-[880px] flex-col gap-5"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        noValidate
      >
        <div id={anchor("basic")} className="scroll-mt-4">
        <Section title={tr("Basic information")}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={tr("Supplier name")} required error={show("company_name")} className="sm:col-span-2">
              <Input className={inputCls} maxLength={200} value={text.company_name} onChange={(e) => set("company_name")(e.target.value)} placeholder={tr("e.g. Hanoi Emerald Hotel")} />
            </Field>
            <fieldset className="flex min-w-0 flex-col gap-1.5 sm:col-span-2" data-invalid={show("categories") ? "true" : undefined}>
              <legend className="mb-1.5 text-type-small font-medium text-ink">
                {tr("Categories")}<span className="text-danger"> *</span>
              </legend>
              <div className="flex flex-wrap gap-2">
                {SUPPLIER_CATEGORIES.map((c) => {
                  const on = categories.includes(c);
                  return (
                    <ChipButton
                      key={c}
                      role="checkbox"
                      selected={on}
                      onClick={() => setCategories((cur) => (on ? cur.filter((x) => x !== c) : SUPPLIER_CATEGORIES.filter((x) => x === c || cur.includes(x))))}
                    >
                      {tx(CATEGORY_LABEL[c])}
                    </ChipButton>
                  );
                })}
              </div>
              {show("categories") ? (
                <span className="text-xs text-danger">{show("categories")}</span>
              ) : (
                <span className="text-xs text-muted">{tr("One or more: what Booking buys from this supplier (rate types).")}</span>
              )}
            </fieldset>
            <Field label={tr("Website")} hint={tr("Optional.")} error={show("website")} className="sm:col-span-2">
              <Input className={inputCls} type="url" maxLength={500} value={text.website} onChange={(e) => set("website")(e.target.value)} placeholder="https://" />
            </Field>
            <Field label={tr("Internal notes")} hint={tr("Staff only. Never shown to customers.")} className="sm:col-span-2">
              <Textarea
                className={textareaCls}
                maxLength={5000}
                value={text.internal_notes}
                onChange={(e) => set("internal_notes")(e.target.value)}
                placeholder={tr("What they are good at, who to call for what, anything the next person should know.")}
              />
            </Field>
          </div>
        </Section>

        </div>

        <div id={anchor("contact")} className="scroll-mt-4">
        <Section title={tr("Contact details")}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={tr("Primary contact person")}>
              <Input className={inputCls} maxLength={200} value={text.contact_name} onChange={(e) => set("contact_name")(e.target.value)} placeholder={tr("Full name")} />
            </Field>
            <Field label={tr("Job title")}>
              <Input className={inputCls} maxLength={120} value={text.contact_title} onChange={(e) => set("contact_title")(e.target.value)} placeholder={tr("e.g. Sales Manager")} />
            </Field>
            <Field label={tr("E-mail address")} error={show("contact_email")}>
              <Input className={inputCls} type="email" maxLength={254} value={text.contact_email} onChange={(e) => set("contact_email")(e.target.value)} placeholder="contact@supplier.com" />
            </Field>
            <Field label={tr("Phone number")}>
              <Input className={inputCls} type="tel" maxLength={40} value={text.contact_phone} onChange={(e) => set("contact_phone")(e.target.value)} placeholder="e.g. +84 24 1234 5678" />
            </Field>
          </div>
        </Section>

        </div>

        <div id={anchor("dmc")} className="scroll-mt-4">{dmcList.section}</div>

        <div id={anchor("legal")} className="scroll-mt-4">{legalTerms.section}</div>

        <div id={anchor("location")} className="scroll-mt-4">
        <Section title={tr("Location")} description={tr("The city is a CIS place, so it matches tours and hotels; the address lines are free text.")}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={tr("Street address")} className="sm:col-span-2">
              <Input className={inputCls} maxLength={500} value={text.address} onChange={(e) => set("address")(e.target.value)} placeholder={tr("Full street address")} />
            </Field>
            <div className="flex min-w-0 flex-col gap-1.5">
              <span className="text-type-small font-medium text-ink">{tr("City / place")}</span>
              <DestinationPicker
                value={place ?? (placeId ? { id: placeId, name: tr("Place not readable now"), country: "CIS" } : null)}
                country={text.country_code}
                onChange={(p) => {
                  setPlace(p ? { id: p.destination_id, name: p.name, country: p.country } : null);
                  setPlaceId(p ? p.destination_id : null);
                  if (p?.country_code) set("country_code")(p.country_code);
                }}
              />
              <span className="text-xs text-muted">{tr("Picking a place fills the country.")}</span>
            </div>
            <Field label={tr("Country")}>
              <Select className={inputCls} value={text.country_code} onChange={(e) => set("country_code")(e.target.value)}>
                <option value="">{tr("Not set")}</option>
                {(countries.data?.items ?? []).map((c) => (
                  <option key={c.iso2} value={c.iso2}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={tr("State / province")} hint={tr("Optional.")}>
              <Input className={inputCls} maxLength={120} value={text.region} onChange={(e) => set("region")(e.target.value)} />
            </Field>
            <Field label={tr("Postal code")} hint={tr("Optional.")}>
              <Input className={inputCls} maxLength={20} value={text.postal_code} onChange={(e) => set("postal_code")(e.target.value)} />
            </Field>
          </div>
        </Section>

        </div>

        <FormErrorBand error={save.isError ? save.error : null} invalid={tried && invalid} />
      </form>
      </div>

      {/* One action bar, stuck to the bottom of the window on every size (UI audit S300: Save sat only in the top band). */}
      <FormActionBar
        attention={tried ? attention : 0}
        changed={editing ? changed.map((f) => fieldLabel[f]) : null}
        back={back}
        submitLabel={tx(submitLabel)}
        busy={save.isPending}
      />
    </PageFrame>
  );
}

/** The contents rail (desktop): a tick on each section with nothing to fix; after a failed Save, an alert icon. */
function FormRail({ labels, errorSections, tried }: { labels: Record<SupplierFormSection, string>; errorSections: SupplierFormSection[]; tried: boolean }) {
  const tr = useT(MSG);
  return (
    <nav aria-label={tr("Form sections")} className="hidden lg:block" data-testid="supplier-form-rail">
      <ol className="sticky top-4 flex flex-col gap-1">
        {SUPPLIER_FORM_SECTIONS.map(({ key }) => (
          <RailItem key={key} section={key} label={labels[key]} bad={errorSections.includes(key)} tried={tried} />
        ))}
      </ol>
    </nav>
  );
}

function RailItem({ section, label, bad, tried }: { section: SupplierFormSection; label: string; bad: boolean; tried: boolean }) {
  const tr = useT(MSG);
  const Icon = !bad ? CircleCheck : tried ? CircleAlert : Circle;
  const colour = !bad ? "text-success" : tried ? "text-danger" : "text-muted2";
  return (
    <li>
      <a href={`#${anchor(section)}`} className="flex items-center gap-2 rounded-md px-2 py-1.5 text-type-small text-body hover:bg-panel hover:text-ink">
        <Icon size={15} aria-hidden="true" className={`shrink-0 ${colour}`} />
        <span className="min-w-0">
          {label}
          <span className="sr-only">: {bad ? tr("needs attention") : tr("complete")}</span>
        </span>
      </a>
    </li>
  );
}

/** The bottom bar: how many fields need attention (after a failed Save), an edit's changed fields, Cancel and Save. */
function FormActionBar({
  attention,
  changed,
  back,
  submitLabel,
  busy,
}: {
  attention: number;
  /** An edit's changed field labels (null on a new supplier). */
  changed: string[] | null;
  back: string;
  submitLabel: string;
  busy: boolean;
}) {
  const tr = useT(MSG);
  return (
    <div className="sticky bottom-0 z-10 border-t border-line bg-bg px-4 py-3 sm:px-8" data-testid="supplier-form-bar">
      <div className="mx-auto flex max-w-[1180px] flex-wrap items-center justify-between gap-3">
        <p role="status" className="min-w-0 flex-[1_1_240px] text-type-small">
          <BarStatus attention={attention} changed={changed} />
        </p>
        <div className="flex items-center gap-2">
          <Link href={back} className="px-3 text-type-small font-medium text-muted hover:text-ink">
            {tr("Cancel")}
          </Link>
          <Button variant="primary" type="submit" form={FORM_ID} disabled={busy}>
            {submitLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}

function BarStatus({ attention, changed }: { attention: number; changed: string[] | null }) {
  const tr = useT(MSG);
  if (attention > 0) return <span className="font-medium text-danger">{tr("{0} field(s) need attention", attention)}</span>;
  if (!changed) return null;
  if (!changed.length) return <span className="text-muted">{tr("No changes yet")}</span>;
  return (
    <span className="text-body" data-testid="supplier-form-changed">
      <span className="font-medium text-ink">{tr("Changed fields:")}</span> {changed.join(", ")}
    </span>
  );
}

/** The error band above the bar: the API's refusal (with its field errors), or the browser's own check. */
function FormErrorBand({ error, invalid }: { error: unknown; invalid: boolean }) {
  const tr = useT(MSG);
  const tx = useTx();
  if (!error && !invalid) return null;
  const apiError = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="rounded-md border border-danger-border bg-danger-soft px-4 py-3 text-type-small text-danger">
      {error ? (
        <>
          <p>{tx(supplierError(error))}</p>
          {apiError?.fieldErrors.map((f, i) => (
            <p key={i}>
              {fieldName(f) || "form"}: {tx(f.msg)}
            </p>
          ))}
        </>
      ) : (
        <p>{tr("Some fields need attention before the supplier can be saved.")}</p>
      )}
    </div>
  );
}
