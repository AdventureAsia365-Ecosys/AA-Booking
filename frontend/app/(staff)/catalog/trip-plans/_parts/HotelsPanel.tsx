"use client";
// app/(staff)/catalog/trip-plans/_parts/HotelsPanel.tsx — AA-1455: the tour's hotels per night (AA-1448, bk-104).
//
// - One row per night (night N = the night after day N): the DMC hotel the tour's components name, the AA hotel
//   assigned to it (whether it prices today and why not), and a flag on a night that left the itinerary (the next tour
//   sync drops it).
// - The tour's choice of what agencies see: the DMC hotels, the AA hotels, or both (two price options).
// - Pick an AA hotel for a night (a search of active hotels, then the room type that prices it; the API checks the fit
//   and answers the reason, shown as is) and remove it; per-agency overrides for this tour.
// Reads pricing.read (the DMC hotel names need supply.read); every edit button needs pricing.write, picking a hotel
// also supply.read (the hotel search). Agencies never see a hotel's supplier (root ADR 0024 d13).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { agencyPricingApi } from "@/lib/api/agencyPricing";
import { priceWorkbenchApi } from "@/lib/api/priceWorkbench";
import { supplyApi } from "@/lib/api/supply";
import { tourChoicesApi, type HotelDisplay, type HotelNight, type TourHotels } from "@/lib/api/tourChoices";
import type { TripPlanDetail } from "@/lib/api/tripPlans";
import { Button, Field, FormDrawer, Input, Section, SegmentedControl, Select, useCan, useToast } from "@/ui";
import { Pill } from "@/ui/booking/StatusBadge";
import { hotelReasonText, nightRows, offItineraryText, type NightRow } from "@/ui/booking/tourChoices";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./HotelsPanel.messages";

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

function stars(n: number | null | undefined): string {
  return n ? `${n}★` : "";
}

export function HotelsPanel({ plan }: { plan: TripPlanDetail }) {
  const t = useT(MSG);
  const q = useQuery({ queryKey: ["tour-hotels", plan.source_id], queryFn: () => tourChoicesApi.hotels(plan.source_id) });
  return (
    <Section title={t("Hotels per night")} description={t("The DMC's hotel of each night, the hotel AA assigns instead, and which hotels agencies see.")}>
      <div className="flex flex-col gap-6" data-testid="hotels-panel">
        {q.isLoading ? (
          <p className="text-type-small text-muted">{t("Loading…")}</p>
        ) : q.data ? (
          <HotelsBody plan={plan} view={q.data} />
        ) : (
          <p className="text-type-small text-danger">{t("The hotels could not be loaded.")}</p>
        )}
      </div>
    </Section>
  );
}

function HotelsBody({ plan, view }: { plan: TripPlanDetail; view: TourHotels }) {
  const t = useT(MSG);
  const canWrite = useCan("pricing.write");
  const canSupply = useCan("supply.read");
  const comps = useQuery({
    queryKey: ["plan-components", plan.source_id],
    queryFn: () => priceWorkbenchApi.components(plan.source_id),
    enabled: canSupply,
  });
  const [picking, setPicking] = useState<NightRow<HotelNight> | null>(null);
  const rows = nightRows(plan.duration_days, comps.data?.items ?? [], view.nights);
  const canPick = canWrite && canSupply && !view.priced_by_package;
  return (
    <>
      {view.priced_by_package && (
        <p className="text-type-small text-muted">{t("This tour is priced by a DMC package (one price for the whole tour), so no night's hotel can be swapped.")}</p>
      )}
      <HotelChoice view={view} canWrite={canWrite} />
      <NightList rows={rows} view={view} canWrite={canWrite} canPick={canPick} onPick={setPicking} />
      <HotelOverrides view={view} canWrite={canWrite} />
      {picking && <PickHotelDrawer sourceId={plan.source_id} row={picking} onClose={() => setPicking(null)} />}
    </>
  );
}

function HotelChoice({ view, canWrite }: { view: TourHotels; canWrite: boolean }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const set = useMutation({
    mutationFn: (mode: HotelDisplay) => tourChoicesApi.setHotelDisplay(view.source_id, mode),
    onSuccess: (next) => {
      qc.setQueryData(["tour-hotels", view.source_id], next);
      toast.success(t("Hotel choice saved"));
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const modes = [
    { value: "dmc" as const, label: t("DMC hotels") },
    { value: "aa" as const, label: t("AA hotels") },
    { value: "both" as const, label: t("Both") },
  ];
  return (
    <div>
      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">{t("Hotels agencies see")}</p>
      {canWrite ? (
        <SegmentedControl
          label={t("Hotels agencies see")}
          options={modes.map((m) => ({ ...m, disabled: set.isPending }))}
          value={view.hotel_display}
          onChange={(mode) => set.mutate(mode)}
          size="sm"
          testId="hotel-display"
        />
      ) : (
        <p className="text-type-small text-ink">{modes.find((m) => m.value === view.hotel_display)?.label}</p>
      )}
    </div>
  );
}

type NightProps = { view: TourHotels; canWrite: boolean; canPick: boolean; onPick: (row: NightRow<HotelNight>) => void };

function NightList({ rows, ...props }: NightProps & { rows: NightRow<HotelNight>[] }) {
  const t = useT(MSG);
  if (rows.length === 0) return <p className="text-type-small text-muted">{t("This tour has no nights.")}</p>;
  return (
    <div>
      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">{t("Nights")}</p>
      {!props.view.itinerary_checked && (
        <p className="mb-2 text-xs text-muted">{t("The itinerary could not be read right now, so nights that left it are not flagged.")}</p>
      )}
      <ul className="flex flex-col divide-y divide-line2 text-type-small" data-testid="hotel-nights">
        {rows.map((r) => (
          <NightItem key={r.night} row={r} {...props} />
        ))}
      </ul>
    </div>
  );
}

/** The DMC hotel's name: from the tour's components, else from the AA night it is replaced on. */
function dmcHotelName(row: NightRow<HotelNight>): string {
  const r = row.assigned?.replaces;
  return row.dmcHotel || (r ? `${r.hotel_name} ${stars(r.star_rating)}`.trim() : "");
}

function NightItem({ row, view, canWrite, canPick, onPick }: NightProps & { row: NightRow<HotelNight> }) {
  const t = useT(MSG);
  const a = row.assigned;
  return (
    <li className="flex flex-col gap-1.5 py-2.5" data-night={row.night}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium text-ink">{t("Night {0}", row.night)}</span>
        {canWrite && <NightActions row={row} sourceId={view.source_id} canPick={canPick && !row.offItinerary} onPick={onPick} />}
      </div>
      <span className="break-words text-muted">
        {t("DMC hotel:")} <span className="text-body">{dmcHotelName(row) || t("none")}</span>
      </span>
      {a && <AssignedLine night={a} />}
      {row.offItinerary && <OffItinerary code={row.offItinerary} />}
    </li>
  );
}

function NightActions({ row, sourceId, canPick, onPick }: { row: NightRow<HotelNight>; sourceId: string; canPick: boolean; onPick: (row: NightRow<HotelNight>) => void }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const remove = useMutation({
    mutationFn: () => tourChoicesApi.unassignNight(sourceId, row.night),
    onSuccess: (next) => {
      qc.setQueryData(["tour-hotels", sourceId], next);
      toast.success(t("AA hotel removed"));
    },
    onError: (e) => toast.error(errorText(e)),
  });
  return (
    <span className="flex flex-wrap gap-1">
      {canPick && (
        <Button size="sm" variant="ghost" onClick={() => onPick(row)}>
          {row.assigned ? t("Change AA hotel") : t("Pick AA hotel")}
        </Button>
      )}
      {row.assigned && (
        <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate()} ariaLabel={t("Remove the AA hotel of night {0}", row.night)}>
          <Trash2 size={14} />
        </Button>
      )}
    </span>
  );
}

function AssignedLine({ night: a }: { night: HotelNight }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <>
      <span className="flex flex-wrap items-center gap-2 break-words">
        <span className="text-muted">{t("AA hotel:")}</span>
        <span className="text-ink">
          {a.hotel_name} {stars(a.star_rating)} · {a.room_type}
        </span>
        {a.prices ? <Pill tone="success">{t("Prices today")}</Pill> : <Pill tone="warning">{t("Not priced")}</Pill>}
      </span>
      {!a.prices && a.reason && <span className="text-xs text-muted">{tx(hotelReasonText(a.reason))}</span>}
    </>
  );
}

function OffItinerary({ code }: { code: string }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <span className="flex flex-wrap items-center gap-2">
      <Pill tone="danger">{t("Off the itinerary")}</Pill>
      <span className="text-xs text-muted">
        {tx(offItineraryText(code))} {t("The next tour sync removes it.")}
      </span>
    </span>
  );
}

/** AA-1448 fit: the API checks the night, destination and class; its 422 message is shown as is. */
function PickHotelDrawer({ sourceId, row, onClose }: { sourceId: string; row: NightRow<HotelNight>; onClose: () => void }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const was = pickStart(row);
  const [pick, setPick] = useState(was);
  const save = useMutation({
    mutationFn: () => tourChoicesApi.assignNight(sourceId, row.night, { hotel_id: pick.hotel, room_type_id: pick.room, note: pick.note.trim() || null }),
    onSuccess: (next) => {
      qc.setQueryData(["tour-hotels", sourceId], next);
      toast.success(t("AA hotel saved"));
      onClose();
    },
  });
  const ready = !!pick.hotel && !!pick.room;
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("AA hotel for night {0}", row.night)}
      onSubmit={() => ready && save.mutate()}
      submitLabel={t("Save")}
      busy={save.isPending}
      dirty={pick.hotel !== was.hotel || pick.room !== was.room}
      error={save.isError ? errorText(save.error) : null}
    >
      <p className="text-type-small text-muted">
        {t("DMC hotel:")} <span className="text-body">{dmcHotelName(row) || t("none")}</span>.{" "}
        {t("The AA hotel must be at the night's destination, with the same star rating as the DMC hotel.")}
      </p>
      <HotelFields row={row} pick={pick} onChange={setPick} />
      {!ready && <p className="text-xs text-muted">{t("Choose a hotel and a room type to save.")}</p>}
    </FormDrawer>
  );
}

type Pick = { hotel: string; room: string; note: string };

function pickStart(row: NightRow<HotelNight>): Pick {
  const a = row.assigned;
  return { hotel: a?.hotel_id ?? "", room: a?.room_type_id ?? "", note: a?.note ?? "" };
}

function HotelFields({ row, pick, onChange }: { row: NightRow<HotelNight>; pick: Pick; onChange: (p: Pick) => void }) {
  const t = useT(MSG);
  const [search, setSearch] = useState("");
  const star = row.assigned?.replaces?.star_rating ?? null;
  const hotels = useQuery({
    queryKey: ["hotels", "pick", search, star],
    queryFn: () => supplyApi.hotels({ q: search.trim() || undefined, status: "active", star_rating: star ? String(star) : undefined }),
  });
  const detail = useQuery({ queryKey: ["hotels", "detail", pick.hotel], queryFn: () => supplyApi.hotel(pick.hotel), enabled: !!pick.hotel });
  const rooms = (detail.data?.room_types ?? []).filter((r) => r.status === "active");
  const options = hotelOptions(hotels.data?.items ?? [], row.assigned, pick.hotel);
  return (
    <>
      <Field label={t("Search hotels")}>
        <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("Hotel name or code")} />
      </Field>
      <Field label={t("Hotel")}>
        <Select
          value={pick.hotel}
          onChange={(e) => onChange({ ...pick, hotel: e.target.value, room: "" })}
          options={[{ value: "", label: hotels.isLoading ? t("Loading…") : t("Choose a hotel") }, ...options]}
        />
      </Field>
      <Field label={t("Room type")}>
        <Select
          value={pick.room}
          disabled={!pick.hotel}
          onChange={(e) => onChange({ ...pick, room: e.target.value })}
          options={[{ value: "", label: t("Choose a room type") }, ...rooms.map((r) => ({ value: r.id, label: r.name }))]}
        />
      </Field>
      <Field label={t("Note (optional)")}>
        <Input value={pick.note} maxLength={500} onChange={(e) => onChange({ ...pick, note: e.target.value })} />
      </Field>
    </>
  );
}

/** The search results as options; the night's current AA hotel stays listed while the search does not find it. */
function hotelOptions(
  found: { id: string; name: string; star_rating: number | null }[],
  current: HotelNight | null,
  chosen: string,
): { value: string; label: string }[] {
  const out = found.map((h) => ({ value: h.id, label: `${h.name} ${stars(h.star_rating)}`.trim() }));
  if (current && chosen === current.hotel_id && !out.some((o) => o.value === chosen)) out.unshift({ value: chosen, label: current.hotel_name });
  return out;
}

function HotelOverrides({ view, canWrite }: { view: TourHotels; canWrite: boolean }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const agencies = useQuery({ queryKey: ["agency-pricing", "terms"], queryFn: () => agencyPricingApi.partnerTerms() });
  const names = new Map((agencies.data?.items ?? []).map((a) => [a.id, a.agency_name]));
  const [partner, setPartner] = useState("");
  const [mode, setMode] = useState<HotelDisplay>("dmc");
  const refresh = () => qc.invalidateQueries({ queryKey: ["tour-hotels", view.source_id] });
  const put = useMutation({
    mutationFn: () => tourChoicesApi.setHotelOverride({ partner_id: partner, source_id: view.source_id, hotel_display: mode }),
    onSuccess: () => {
      toast.success(t("Agency override saved"));
      setPartner("");
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => tourChoicesApi.removeHotelOverride(id),
    onSuccess: () => {
      toast.success(t("Agency override removed"));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const label: Record<HotelDisplay, string> = { dmc: t("DMC hotels"), aa: t("AA hotels"), both: t("Both") };
  return (
    <div>
      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">{t("Agency overrides")}</p>
      {view.overrides.length === 0 ? (
        <p className="text-type-small text-muted">{t("No agency override: every agency sees the tour's choice.")}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line2 text-type-small" data-testid="hotel-overrides">
          {view.overrides.map((o) => (
            <li key={o.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="min-w-0">
                <span className="font-medium text-ink">{names.get(o.partner_id) ?? t("One agency")}</span>
                <span className="text-muted"> · {label[o.hotel_display]}</span>
              </span>
              {canWrite && (
                <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate(o.id)} ariaLabel={t("Remove this override")}>
                  <Trash2 size={14} />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && (
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <Field label={t("Agency")}>
            <Select
              value={partner}
              onChange={(e) => setPartner(e.target.value)}
              options={[{ value: "", label: t("Choose an agency") }, ...(agencies.data?.items ?? []).map((a) => ({ value: a.id, label: a.agency_name }))]}
            />
          </Field>
          <Field label={t("Sees")}>
            <Select value={mode} onChange={(e) => setMode(e.target.value as HotelDisplay)} options={(["dmc", "aa", "both"] as const).map((m) => ({ value: m, label: label[m] }))} />
          </Field>
          <Button size="sm" variant="primary" disabled={!partner || put.isPending} onClick={() => put.mutate()}>
            {t("Save override")}
          </Button>
        </div>
      )}
    </div>
  );
}
