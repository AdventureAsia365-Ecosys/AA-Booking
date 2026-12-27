"use client";
// app/(staff)/services/_parts/ServiceFormDrawer.tsx — Add service / Edit service (AA-823, bk-010; UI spec §6.3). One
// form for activity, transfer, guide, entrance and meal: supplier (fixed once created; it needs the matching category),
// type, internal title, pricing unit of its rates (fixed once it has rates), CIS place, an optional CIS catalog
// reference, max group size, duration, inclusions and internal notes. The title is a working name for staff: the
// customer-facing text is CIS content (O7).
// AA-996 (Figma ADD NEW ACTIVITY / EDIT ACTIVITY): the form also shows that customer text, read-only "From CIS": on
// edit the content CIS published for this service (status, description, highlights) with "Edit in CIS ↗" (the
// CIS-served edit_url path); on add a note that CIS drafts it from these facts after the save.

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { SERVICE_TYPES, supplyApi, type ServiceBody, type ServiceDetail, type ServiceType, type ServiceUnit } from "@/lib/api/supply";
import { AiNotice, aiTextAttrs, showsAiBadge, Input, Select, Textarea, FormDrawer, useStaff, useToast } from "@/ui";
import { FormField, errorFor, inputCls } from "@/app/(staff)/_parts/FormField";
import { CATEGORY_FOR, SERVICE_TYPE_LABEL, SERVICE_UNIT_OPTIONS, SupplierSelect, joinList, splitList, supplyError } from "@/app/(staff)/_parts/supply";
import { textareaCls } from "@/app/(staff)/cases/_parts/fields";
import { useCountries } from "@/app/(staff)/cases/_parts/CountryPicker";
import { DestinationPicker, type PickedPlace } from "@/app/(staff)/suppliers/_parts/DestinationPicker";
import { CisField, CisFieldset } from "@/app/(staff)/_parts/CisFields";
import { cisEditUrl } from "@/app/(staff)/_parts/SupplyContent";
import { CIS_ADMIN_URL } from "@/lib/config";
import { CIS_EDITOR_ROLES } from "@/app/(staff)/catalog/trip-plans/_parts/shared";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./ServiceFormDrawer.messages";

/** The unit a new service of each type is priced in (AA-1259: the price setup drawer creates services too). */
export const DEFAULT_UNIT: Record<ServiceType, ServiceUnit> = {
  activity: "person",
  transfer: "vehicle",
  guide: "day",
  entrance: "person",
  meal: "person",
};

export function ServiceFormDrawer({
  service,
  onClose,
  onSaved,
}: {
  service?: ServiceDetail;
  onClose: () => void;
  onSaved?: (s: ServiceDetail) => void;
}) {
  const tr = useT(MSG);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const countries = useCountries();
  const initial = {
    supplier_id: service?.supplier_id ?? "",
    service_type: (service?.service_type ?? "activity") as ServiceType,
    title: service?.title ?? "",
    unit: (service?.unit ?? "person") as ServiceUnit,
    country_code: service?.country_code ?? "",
    source_id: service?.source_id ?? "",
    max_group_size: service?.max_group_size ? String(service.max_group_size) : "",
    duration: service?.duration_minutes ? String(service.duration_minutes) : "",
    inclusions: joinList(service?.inclusions),
    internal_notes: service?.internal_notes ?? "",
  };
  const [form, setForm] = useState(initial);
  const [place, setPlace] = useState<PickedPlace | null>(service?.destination ?? null);
  const [placeId, setPlaceId] = useState<string | null>(service?.destination_id ?? null);
  const [localError, setLocalError] = useState<string | null>(null);
  const set = <K extends keyof typeof form>(k: K) => (v: (typeof form)[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = JSON.stringify(form) !== JSON.stringify(initial) || placeId !== (service?.destination_id ?? null);
  const unitLocked = !!service && service.rates_in_force > 0;

  const save = useMutation({
    mutationFn: (body: ServiceBody) => (service ? supplyApi.updateService(service.code, body) : supplyApi.createService(body)),
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: ["services"] });
      qc.invalidateQueries({ queryKey: ["service"] });
      toast.success(service ? tr("{0} saved.", s.title) : tr("{0} added as {1}.", s.title, s.code));
      onSaved?.(s);
      onClose();
    },
  });

  function submit() {
    if (!service && !form.supplier_id) return setLocalError(tr("Pick the supplier that delivers this service."));
    if (!form.title.trim()) return setLocalError(tr("Give the service a working title."));
    const group = form.max_group_size ? Number(form.max_group_size) : null;
    if (group !== null && (!Number.isInteger(group) || group < 1 || group > 999)) return setLocalError(tr("Max group size is a whole number from 1 to 999."));
    const minutes = form.duration ? Number(form.duration) : null;
    if (minutes !== null && (!Number.isInteger(minutes) || minutes < 1)) return setLocalError(tr("Duration is a whole number of minutes."));
    setLocalError(null);
    const clean = (v: string) => v.trim() || null;
    const body: ServiceBody = {
      service_type: form.service_type,
      title: form.title.trim(),
      unit: form.unit,
      destination_id: placeId,
      country_code: clean(form.country_code),
      source_id: clean(form.source_id),
      max_group_size: group,
      duration_minutes: minutes,
      inclusions: splitList(form.inclusions),
      internal_notes: clean(form.internal_notes),
    };
    if (service && unitLocked) delete body.unit;
    save.mutate(service ? body : { ...body, supplier_id: form.supplier_id });
  }

  const fe = save.error instanceof ApiError ? save.error.fieldErrors : [];
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={service ? tr("Edit {0}", service.title) : tr("Add service")}
      submitLabel={service ? tr("Save service") : tr("Add service")}
      onSubmit={submit}
      busy={save.isPending}
      dirty={dirty}
      error={localError ?? (fe.length ? null : supplyError(save.error))}
      fieldErrors={fe}
      width={560}
    >
      <p className="text-type-small text-muted">
        {tr("What Booking buys from the supplier. The title is for staff; the text customers read is written in CIS.")}
      </p>
      <ServiceCisContent service={service} />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <FormField label={tr("Type")} required error={errorFor(fe, "service_type")}>
          <Select
            className={inputCls}
            value={form.service_type}
            onChange={(e) => {
              const t = e.target.value as ServiceType;
              setForm((f) => ({ ...f, service_type: t, unit: service ? f.unit : DEFAULT_UNIT[t], supplier_id: service ? f.supplier_id : "" }));
            }}
          >
            {SERVICE_TYPES.map((t) => (
              <option key={t} value={t}>
                {tx(SERVICE_TYPE_LABEL[t])}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField
          label={tr("Rates are")}
          required
          locked={unitLocked}
          hint={unitLocked ? tr("Fixed: this service already has rates in this unit.") : tr("The unit its net rates are entered in.")}
          error={errorFor(fe, "unit")}
        >
          <Select className={inputCls} value={form.unit} onChange={(e) => set("unit")(e.target.value as ServiceUnit)} disabled={unitLocked}>
            {SERVICE_UNIT_OPTIONS.map((u) => (
              <option key={u.value} value={u.value}>
                {tx(u.label)}
              </option>
            ))}
          </Select>
        </FormField>
      </div>
      {service ? (
        <FormField label={tr("Supplier")} locked hint={tr("A service stays with the supplier it was created under (its rates live there).")}>
          <Input className={inputCls} value={`${service.supplier_name} (${service.supplier_code})`} disabled />
        </FormField>
      ) : (
        <FormField label={tr("Supplier")} required hint={tr("Active suppliers with the matching category.")} error={errorFor(fe, "supplier_id")}>
          <SupplierSelect value={form.supplier_id} category={CATEGORY_FOR[form.service_type]} onChange={(v) => set("supplier_id")(v)} />
        </FormField>
      )}
      <FormField label={tr("Working title")} required error={errorFor(fe, "title")}>
        <Input className={inputCls} maxLength={200} value={form.title} onChange={(e) => set("title")(e.target.value)} placeholder={tr("e.g. Old Quarter street food walk")} />
      </FormField>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <span className="text-type-small font-medium text-ink">{tr("City / place")}</span>
          <DestinationPicker
            value={place ?? (placeId ? { id: placeId, name: tr("Place not readable now"), country: "CIS" } : null)}
            country={form.country_code}
            onChange={(p) => {
              setPlace(p ? { id: p.destination_id, name: p.name, country: p.country } : null);
              setPlaceId(p?.destination_id ?? null);
              if (p?.country_code) set("country_code")(p.country_code);
            }}
          />
          <span className="text-xs text-muted">{tr("A CIS place. Picking one fills the country.")}</span>
        </div>
        <FormField label={tr("Country")} error={errorFor(fe, "country_code")}>
          <Select className={inputCls} value={form.country_code} onChange={(e) => set("country_code")(e.target.value)}>
            <option value="">—</option>
            {(countries.data?.items ?? []).map((c) => (
              <option key={c.iso2} value={c.iso2}>
                {c.name}
              </option>
            ))}
          </Select>
        </FormField>
      </div>
      <div className="grid grid-cols-2 gap-4">
        <FormField label={tr("Max group size")} error={errorFor(fe, "max_group_size")}>
          <Input type="number" min={1} max={999} className={inputCls} value={form.max_group_size} onChange={(e) => set("max_group_size")(e.target.value)} />
        </FormField>
        <FormField label={tr("Duration (minutes)")} error={errorFor(fe, "duration_minutes")}>
          <Input type="number" min={1} className={inputCls} value={form.duration} onChange={(e) => set("duration")(e.target.value)} />
        </FormField>
      </div>
      <FormField label={tr("Inclusions")} hint={tr("Separate with commas, e.g. Guide, Tastings, Water.")} error={errorFor(fe, "inclusions")}>
        <Input className={inputCls} value={form.inclusions} onChange={(e) => set("inclusions")(e.target.value)} />
      </FormField>
      <FormField label={tr("CIS catalog reference")} hint={tr("Optional: the CIS component or tour id this service delivers.")} error={errorFor(fe, "source_id")}>
        <Input className={`${inputCls} font-mono`} maxLength={120} value={form.source_id} onChange={(e) => set("source_id")(e.target.value)} />
      </FormField>
      <FormField label={tr("Internal notes")} hint={tr("Staff only.")} error={errorFor(fe, "internal_notes")}>
        <Textarea className={textareaCls} maxLength={5000} value={form.internal_notes} onChange={(e) => set("internal_notes")(e.target.value)} />
      </FormField>
    </FormDrawer>
  );
}

const CONTENT_STATUS_LABEL: Record<string, string> = {
  none: "Not drafted yet",
  draft: "Draft in CIS",
  in_review: "In review in CIS",
  published: "Published",
  stale: "Needs update in CIS",
  unpublished: "Unpublished",
};

/** The customer text of the service, read-only (CIS supply content, AA-835 S4). */
function ServiceCisContent({ service }: { service?: ServiceDetail }) {
  const tr = useT(MSG);
  const tx = useTx();
  const me = useStaff();
  if (!service) {
    return (
      <CisFieldset
        title={tr("Customer text")}
        description={tr("After you add the service, CIS drafts the description customers read from these facts; it is reviewed and edited in CIS.")}
      />
    );
  }
  const content = service.content;
  if (!content) {
    return <CisFieldset title={tr("Customer text")} description={tr("CIS content is not readable right now; it is edited in CIS.")} />;
  }
  const href = cisEditUrl(content.edit_url);
  // "Edit in CIS" only for the roles that edit content in CIS (admin, content creator), as in every other CIS block.
  const editor = CIS_EDITOR_ROLES.has(me.role);
  return (
    <CisFieldset
      title={tr("Customer text")}
      editPath={editor && href ? href.slice(CIS_ADMIN_URL.length) : null}
      description={editor ? undefined : tr("Ask the content team to change it in CIS.")}
    >
      <CisField label={tr("Status")}>{CONTENT_STATUS_LABEL[content.content_status] ?? content.content_status}</CisField>
      <CisField label={tr("Highlights")}>{content.highlights.length ? content.highlights.join(" · ") : null}</CisField>
      <CisField label={tr("Description")} multiline wide>
        {content.description ? (
          <>
            {showsAiBadge(content.description, content.ai) && (
              <AiNotice form="badge" testId="service-form-ai-badge" style={{ marginRight: 6 }} />
            )}
            <span {...aiTextAttrs(content.description, content.ai)}>{tx(content.description)}</span>
          </>
        ) : null}
      </CisField>
    </CisFieldset>
  );
}
