"use client";
// app/(staff)/pricing/workbench/_parts/CreateSupplySheet.tsx — AA-1259 (S300 audit J-05): create the hotel (with one
// room type) or the service a day of the tour needs, inside the hotels & services drawer, so staff never leave the
// tour for /suppliers/new or /hotels. The few facts a price needs only: the supplier (active, with the matching
// category), the name, the room type (a hotel night is priced per room type) or the service type and its unit, and the
// country (prefilled from the tour's). POST /booking/hotels then POST …/room-types, or POST /booking/services, with
// the same rules as the full forms (HotelFormDrawer / ServiceFormDrawer): a hotel that looks like one already in
// Booking answers 409 with its candidates, so staff choose that one instead or say why this one is different. The
// created item is handed back (onCreated) and joins the tour's set on the drawer's Save, like an accepted suggestion.
// Address, place, photos and the rest stay on the hotel and service pages. A created record that is not active (its
// maker lacks supplier.activate, or the supplier is not active) waits for a second person: the sheet says so and links
// the record (new tab) instead of adding a room type or handing it back, so nothing inactive joins the tour.
// AA-1484: a sheet tells the row around it (onChanged) whether it holds something typed or picked, and its writes carry
// SHEET_WRITE, so the row and the drawer ask before it is lost and do not close while it is being created.

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import {
  SERVICE_TYPES,
  supplyApi,
  type HotelBody,
  type HotelCandidate,
  type HotelDetail,
  type ServiceType,
  type ServiceUnit,
} from "@/lib/api/supply";
import { useChanged, useReportChanged } from "@/ui/booking/useChanged";
import { countryCodeFor, serviceTypeFor, waitsForActivation } from "@/ui/booking/priceWorkbench";
import { Button, Input, Select, Textarea, useT, useToast } from "@/ui";
import { useTx } from "@/ui/local/useTx";
import { FormField, errorFor, inputCls } from "@/app/(staff)/_parts/FormField";
import { CATEGORY_FOR, SERVICE_TYPE_LABEL, SERVICE_UNIT_OPTIONS, SupplierSelect, supplyError } from "@/app/(staff)/_parts/supply";
import { useCountries } from "@/app/(staff)/cases/_parts/CountryPicker";
import { DEFAULT_UNIT } from "@/app/(staff)/services/_parts/ServiceFormDrawer";
import { M } from "./messages";

/** Every create of a sheet: neither the sheet nor its drawer closes while one runs. */
export const SHEET_WRITE = ["create-supply-sheet"];

export interface CreatedItem {
  kind: "room_type" | "service";
  id: string;
  label: string;
}

type Dup = { code: string; candidates: HotelCandidate[] };

/** A record created inactive: it waits for a second person to activate it (``href`` opens it in a new tab). */
interface Waiting {
  label: string;
  href: string;
}

type Outcome = { item: CreatedItem; waiting?: undefined } | { item?: undefined; waiting: Waiting };

/** The 409 of a hotel that is (``hotel_duplicate``) or may be (``hotel_possible_duplicate``) one already in Booking. */
function duplicateOf(err: unknown): Dup | null {
  if (!(err instanceof ApiError) || !["hotel_duplicate", "hotel_possible_duplicate"].includes(err.code)) return null;
  return { code: err.code, candidates: (err.body.candidates as HotelCandidate[] | undefined) ?? [] };
}

/** The sheet's error line for a failed create (null while nothing failed). */
function failureText(err: Error | null, tx: (text: string) => string): string | null {
  return err ? tx(supplyError(err) ?? "") : null;
}

function useTourCountry(tourCountry: string | null | undefined): string {
  const countries = useCountries();
  return countryCodeFor(tourCountry, countries.data?.items ?? []);
}

/** The country staff picked, "" while it is still the tour's own (prefilled once the list is loaded: not a change). */
function pickedCountry(picked: string, prefilled: string): string {
  return picked === prefilled ? "" : picked;
}

function CountrySelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const t = useT(M);
  const countries = useCountries();
  return (
    <FormField label={t("sheetCountry")}>
      <Select className={inputCls} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        {(countries.data?.items ?? []).map((c) => (
          <option key={c.iso2} value={c.iso2}>
            {c.name}
          </option>
        ))}
      </Select>
    </FormField>
  );
}

function SheetFrame({
  title,
  intro,
  error,
  busy,
  onCancel,
  onSubmit,
  children,
}: {
  title: string;
  intro: string;
  error: string | null;
  busy: boolean;
  onCancel: () => void;
  onSubmit: () => void;
  children: React.ReactNode;
}) {
  const t = useT(M);
  return (
    <div className="flex min-w-0 flex-col gap-3 rounded-md border border-line bg-bg p-3" data-testid="create-supply-sheet">
      <p className="text-type-small font-semibold text-ink">{title}</p>
      <p className="text-xs text-muted">{intro}</p>
      {children}
      {error && (
        <p className="rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-type-small text-body" role="alert">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" disabled={busy} onClick={onSubmit}>
          {busy ? t("sheetCreating") : t("sheetCreate")}
        </Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={onCancel}>
          {t("cancel")}
        </Button>
      </div>
    </div>
  );
}

function DuplicateNotice({ dup, reason, onReason, onUseExisting }: { dup: Dup; reason: string; onReason: (v: string) => void; onUseExisting: () => void }) {
  const t = useT(M);
  return (
    <div role="alert" className="flex flex-col gap-2 rounded-md border border-warning bg-warning-soft p-3 text-type-small text-body" data-testid="sheet-duplicates">
      <p className="font-medium text-ink">{dup.code === "hotel_duplicate" ? t("sheetDupBlock") : t("sheetDupWarn")}</p>
      <ul className="flex flex-col gap-0.5 text-xs">
        {dup.candidates.map((c) => (
          <li key={c.id}>
            {c.code} {c.name} · {t("sheetAlike", c.similarity)}
            {c.distance_m != null ? ` · ${c.distance_m} m` : ""}
          </li>
        ))}
      </ul>
      <Button size="sm" variant="secondary" className="self-start" onClick={onUseExisting}>
        {t("sheetUseExisting")}
      </Button>
      {dup.code === "hotel_possible_duplicate" && (
        <FormField label={t("sheetDupReason")}>
          <Textarea className="w-full" maxLength={300} value={reason} onChange={(e) => onReason(e.target.value)} />
        </FormField>
      )}
    </div>
  );
}

function WaitingNotice({ waiting, onClose }: { waiting: Waiting; onClose: () => void }) {
  const t = useT(M);
  return (
    <div role="status" className="flex min-w-0 flex-col gap-2 rounded-md border border-warning bg-warning-soft p-3 text-type-small text-body" data-testid="sheet-waits">
      <p className="break-words">{t("sheetWaits", waiting.label)}</p>
      <span className="flex flex-wrap items-center gap-3">
        <Link href={waiting.href} target="_blank" rel="noopener" className="font-semibold text-accent-deep hover:underline">
          {t("sheetOpenRecord")}
        </Link>
        <Button size="sm" variant="ghost" onClick={onClose}>
          {t("needClose")}
        </Button>
      </span>
    </div>
  );
}

/** The POST /booking/hotels body of the sheet (the reason only when staff gave one). */
function hotelBody(form: { supplier_id: string; name: string }, countryCode: string, reason: string): HotelBody {
  const text = reason.trim();
  return {
    supplier_id: form.supplier_id,
    name: form.name.trim(),
    country_code: countryCode || null,
    ...(text ? { not_duplicate_reason: text } : {}),
  };
}

/** The hotel (unless one was kept from an earlier try), then its room type. An inactive hotel takes no room type
 *  (409 hotel_inactive): it stops there and waits for a second person. */
async function createHotelAndRoom(kept: HotelDetail | null, body: HotelBody, room: string, keep: (h: HotelDetail) => void): Promise<Outcome> {
  const made = kept ?? (await supplyApi.createHotel(body));
  keep(made);
  if (waitsForActivation(made.status)) return { waiting: { label: `${made.code} ${made.name}`, href: `/hotels?hotel=${encodeURIComponent(made.code)}` } };
  const created = await supplyApi.createRoomType(made.code, { name: room });
  return { item: { kind: "room_type", id: created.id, label: `${made.code} ${made.name} · ${created.name}` } };
}

/** A hotel and one room type for a night of the tour. A hotel created before its room type failed is kept, so the next
 *  try only adds the room type. */
export function CreateHotelSheet({
  tourCountry,
  onCreated,
  onCancel,
  onUseExisting,
  onChanged,
}: {
  tourCountry: string | null | undefined;
  /** Stable: whether the sheet holds something not created yet. */
  onChanged: (changed: boolean) => void;
  onCreated: (item: CreatedItem) => void;
  onCancel: () => void;
  onUseExisting: () => void;
}) {
  const t = useT(M);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const country = useTourCountry(tourCountry);
  const [form, setForm] = useState({ supplier_id: "", name: "", room: t("sheetRoomTypeDefault"), country: "" });
  const [reason, setReason] = useState("");
  const [hotel, setHotel] = useState<HotelDetail | null>(null);
  const [local, setLocal] = useState<string | null>(null);
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  const countryCode = form.country || country;
  const changed = useChanged({ ...form, country: pickedCountry(form.country, country), reason });
  useReportChanged(changed && !waiting, onChanged);
  const save = useMutation({
    mutationKey: SHEET_WRITE,
    mutationFn: () => createHotelAndRoom(hotel, hotelBody(form, countryCode, reason), form.room.trim(), setHotel),
    onSuccess: (out) => {
      qc.invalidateQueries({ queryKey: ["hotels"] });
      qc.invalidateQueries({ queryKey: ["supply", "options"] });
      if (out.waiting) return setWaiting(out.waiting);
      toast.success(t("sheetCreated", out.item.label));
      onCreated(out.item);
    },
  });
  if (waiting) return <WaitingNotice waiting={waiting} onClose={onCancel} />;
  function submit() {
    if (!hotel && !form.supplier_id) return setLocal(t("sheetNeedSupplier"));
    if ((!hotel && !form.name.trim()) || !form.room.trim()) return setLocal(t("sheetNeedName"));
    setLocal(null);
    save.mutate();
  }
  const fe = save.error instanceof ApiError ? save.error.fieldErrors : [];
  const dup = duplicateOf(save.error);
  const failed = dup ? null : failureText(save.error, tx);
  return (
    <SheetFrame title={t("sheetHotelTitle")} intro={hotel ? t("sheetHotelKept", hotel.code) : t("sheetHotelIntro")} error={local ?? failed} busy={save.isPending} onCancel={onCancel} onSubmit={submit}>
      {!hotel && (
        <>
          <FormField label={t("sheetSupplier")} required error={errorFor(fe, "supplier_id")}>
            <SupplierSelect value={form.supplier_id} category="hotel" onChange={(v) => setForm((f) => ({ ...f, supplier_id: v }))} />
          </FormField>
          <FormField label={t("sheetHotelName")} required error={errorFor(fe, "name")}>
            <Input className={inputCls} maxLength={200} value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
          </FormField>
          <CountrySelect value={countryCode} onChange={(v) => setForm((f) => ({ ...f, country: v }))} />
          {dup && <DuplicateNotice dup={dup} reason={reason} onReason={setReason} onUseExisting={onUseExisting} />}
        </>
      )}
      <FormField label={t("sheetRoomType")} required error={errorFor(fe, "name")}>
        <Input className={inputCls} maxLength={120} value={form.room} onChange={(e) => setForm((f) => ({ ...f, room: e.target.value }))} />
      </FormField>
    </SheetFrame>
  );
}

/** A service for a day of the tour; its type starts as the need's kind, its unit as that type's usual unit. */
export function CreateServiceSheet({
  needKind,
  tourCountry,
  onCreated,
  onCancel,
  onChanged,
}: {
  needKind: string;
  tourCountry: string | null | undefined;
  /** Stable: whether the sheet holds something not created yet. */
  onChanged: (changed: boolean) => void;
  onCreated: (item: CreatedItem) => void;
  onCancel: () => void;
}) {
  const t = useT(M);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const country = useTourCountry(tourCountry);
  const first = serviceTypeFor(needKind);
  const [form, setForm] = useState<{ supplier_id: string; type: ServiceType; unit: ServiceUnit; title: string; country: string }>({
    supplier_id: "",
    type: first,
    unit: DEFAULT_UNIT[first],
    title: "",
    country: "",
  });
  const [local, setLocal] = useState<string | null>(null);
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  const countryCode = form.country || country;
  const changed = useChanged({ ...form, country: pickedCountry(form.country, country) });
  useReportChanged(changed && !waiting, onChanged);
  const save = useMutation({
    mutationKey: SHEET_WRITE,
    mutationFn: () =>
      supplyApi.createService({
        supplier_id: form.supplier_id,
        service_type: form.type,
        unit: form.unit,
        title: form.title.trim(),
        country_code: countryCode || null,
      }),
    onSuccess: (s) => {
      const item = { kind: "service" as const, id: s.id, label: `${s.code} ${s.title}` };
      qc.invalidateQueries({ queryKey: ["services"] });
      qc.invalidateQueries({ queryKey: ["supply", "options"] });
      // An inactive service cannot join a tour (422 unknown_component on Save): it waits for a second person.
      if (waitsForActivation(s.status)) return setWaiting({ label: item.label, href: `/services/${encodeURIComponent(s.code)}` });
      toast.success(t("sheetCreated", item.label));
      onCreated(item);
    },
  });
  if (waiting) return <WaitingNotice waiting={waiting} onClose={onCancel} />;
  function submit() {
    if (!form.supplier_id) return setLocal(t("sheetNeedSupplier"));
    if (!form.title.trim()) return setLocal(t("sheetNeedName"));
    setLocal(null);
    save.mutate();
  }
  const fe = save.error instanceof ApiError ? save.error.fieldErrors : [];
  const failed = failureText(save.error, tx);
  return (
    <SheetFrame title={t("sheetServiceTitle")} intro={t("sheetServiceIntro")} error={local ?? failed} busy={save.isPending} onCancel={onCancel} onSubmit={submit}>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <FormField label={t("sheetServiceType")} required error={errorFor(fe, "service_type")}>
          <Select
            className={inputCls}
            value={form.type}
            onChange={(e) => {
              const type = e.target.value as ServiceType;
              setForm((f) => ({ ...f, type, unit: DEFAULT_UNIT[type], supplier_id: "" }));
            }}
          >
            {SERVICE_TYPES.map((s) => (
              <option key={s} value={s}>
                {tx(SERVICE_TYPE_LABEL[s])}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField label={t("sheetUnit")} required error={errorFor(fe, "unit")}>
          <Select className={inputCls} value={form.unit} onChange={(e) => setForm((f) => ({ ...f, unit: e.target.value as ServiceUnit }))}>
            {SERVICE_UNIT_OPTIONS.map((u) => (
              <option key={u.value} value={u.value}>
                {tx(u.label)}
              </option>
            ))}
          </Select>
        </FormField>
      </div>
      <FormField label={t("sheetSupplier")} required error={errorFor(fe, "supplier_id")}>
        <SupplierSelect value={form.supplier_id} category={CATEGORY_FOR[form.type]} onChange={(v) => setForm((f) => ({ ...f, supplier_id: v }))} />
      </FormField>
      <FormField label={t("sheetServiceTitleField")} required error={errorFor(fe, "title")}>
        <Input className={inputCls} maxLength={200} value={form.title} onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))} />
      </FormField>
      <CountrySelect value={countryCode} onChange={(v) => setForm((f) => ({ ...f, country: v }))} />
    </SheetFrame>
  );
}
