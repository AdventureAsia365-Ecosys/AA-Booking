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
  const canWrite = useCan("pricing.write");
  const canSupply = useCan("supply.read");
  const sourceId = plan.source_id;
  const q = useQuery({ queryKey: ["tour-hotels", sourceId], queryFn: () => tourChoicesApi.hotels(sourceId) });
  const comps = useQuery({ queryKey: ["plan-components", sourceId], queryFn: () => priceWorkbenchApi.components(sourceId), enabled: canSupply });
  const [picking, setPicking] = useState<NightRow<HotelNight> | null>(null);
  const view = q.data;
  const rows = view ? nightRows(plan.duration_days, comps.data?.items ?? [], view.nights) : [];
  return (
    <Section title={t("Hotels per night")} description={t("The DMC's hotel of each night, the hotel AA assigns instead, and which hotels agencies see.")}>
      <div className="flex flex-col gap-6" data-testid="hotels-panel">
        {q.isLoading ? (
          <p className="text-type-small text-muted">{t("Loading…")}</p>
        ) : q.isError || !view ? (
          <p className="text-type-small text-danger">{t("The hotels could not be loaded.")}</p>
        ) : (
          <>
            {view.priced_by_package && (
              <p className="text-type-small text-muted">{t("This tour is priced by a DMC package (one price for the whole tour), so no night's hotel can be swapped.")}</p>
            )}
            <HotelChoice view={view} canWrite={canWrite} />
            <NightList rows={rows} view={view} canWrite={canWrite} canPick={canWrite && canSupply && !view.priced_by_package} onPick={setPicking} />
            <HotelOverrides view={view} canWrite={canWrite} />
          </>
        )}
      </div>
      {picking && <PickHotelDrawer sourceId={sourceId} row={picking} onClose={() => setPicking(null)} />}
    </Section>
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

function NightList({
  rows,
  view,
  canWrite,
  canPick,
  onPick,
}: {
  rows: NightRow<HotelNight>[];
  view: TourHotels;
  canWrite: boolean;
  canPick: boolean;
  onPick: (row: NightRow<HotelNight>) => void;
}) {
  const t = useT(MSG);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const remove = useMutation({
    mutationFn: (night: number) => tourChoicesApi.unassignNight(view.source_id, night),
    onSuccess: (next) => {
      qc.setQueryData(["tour-hotels", view.source_id], next);
      toast.success(t("AA hotel removed"));
    },
    onError: (e) => toast.error(errorText(e)),
  });
  if (rows.length === 0) return <p className="text-type-small text-muted">{t("This tour has no nights.")}</p>;
  return (
    <div>
      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">{t("Nights")}</p>
      {!view.itinerary_checked && (
        <p className="mb-2 text-xs text-muted">{t("The itinerary could not be read right now, so nights that left it are not flagged.")}</p>
      )}
      <ul className="flex flex-col divide-y divide-line2 text-type-small" data-testid="hotel-nights">
        {rows.map((r) => {
          const a = r.assigned;
          const dmcHotel = r.dmcHotel || (a?.replaces ? `${a.replaces.hotel_name} ${stars(a.replaces.star_rating)}`.trim() : "");
          return (
            <li key={r.night} className="flex flex-col gap-1.5 py-2.5" data-night={r.night}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-ink">{t("Night {0}", r.night)}</span>
                {canWrite && (
                  <span className="flex flex-wrap gap-1">
                    {canPick && !r.offItinerary && (
                      <Button size="sm" variant="ghost" onClick={() => onPick(r)}>
                        {a ? t("Change AA hotel") : t("Pick AA hotel")}
                      </Button>
                    )}
                    {a && (
                      <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate(r.night)} ariaLabel={t("Remove the AA hotel of night {0}", r.night)}>
                        <Trash2 size={14} />
                      </Button>
                    )}
                  </span>
                )}
              </div>
              <span className="break-words text-muted">
                {t("DMC hotel:")} <span className="text-body">{dmcHotel || t("none")}</span>
              </span>
              {a && (
                <span className="flex flex-wrap items-center gap-2 break-words">
                  <span className="text-muted">{t("AA hotel:")}</span>
                  <span className="text-ink">
                    {a.hotel_name} {stars(a.star_rating)} · {a.room_type}
                  </span>
                  {a.prices ? <Pill tone="success">{t("Prices today")}</Pill> : <Pill tone="warning">{t("Not priced")}</Pill>}
                </span>
              )}
              {a && !a.prices && a.reason && <span className="text-xs text-muted">{tx(hotelReasonText(a.reason))}</span>}
              {r.offItinerary && (
                <span className="flex flex-wrap items-center gap-2">
                  <Pill tone="danger">{t("Off the itinerary")}</Pill>
                  <span className="text-xs text-muted">{tx(offItineraryText(r.offItinerary))} {t("The next tour sync removes it.")}</span>
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function PickHotelDrawer({ sourceId, row, onClose }: { sourceId: string; row: NightRow<HotelNight>; onClose: () => void }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const [search, setSearch] = useState("");
  const [hotel, setHotel] = useState(row.assigned?.hotel_id ?? "");
  const [room, setRoom] = useState(row.assigned?.room_type_id ?? "");
  const [note, setNote] = useState(row.assigned?.note ?? "");
  const star = row.assigned?.replaces?.star_rating;
  const hotels = useQuery({
    queryKey: ["hotels", "pick", search, star ?? null],
    queryFn: () => supplyApi.hotels({ q: search.trim() || undefined, status: "active", star_rating: star ? String(star) : undefined }),
  });
  const detail = useQuery({ queryKey: ["hotels", "detail", hotel], queryFn: () => supplyApi.hotel(hotel), enabled: !!hotel });
  const rooms = (detail.data?.room_types ?? []).filter((r) => r.status === "active");
  const save = useMutation({
    mutationFn: () => tourChoicesApi.assignNight(sourceId, row.night, { hotel_id: hotel, room_type_id: room, note: note.trim() || null }),
    onSuccess: (next) => {
      qc.setQueryData(["tour-hotels", sourceId], next);
      toast.success(t("AA hotel saved"));
      onClose();
    },
  });
  const options = (hotels.data?.items ?? []).map((h) => ({ value: h.id, label: `${h.name} ${stars(h.star_rating)}`.trim() }));
  if (hotel && row.assigned && !options.some((o) => o.value === hotel)) options.unshift({ value: hotel, label: row.assigned.hotel_name });
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("AA hotel for night {0}", row.night)}
      onSubmit={() => hotel && room && save.mutate()}
      submitLabel={t("Save")}
      busy={save.isPending}
      dirty={hotel !== (row.assigned?.hotel_id ?? "") || room !== (row.assigned?.room_type_id ?? "")}
      error={save.isError ? errorText(save.error) : null}
    >
      <p className="text-type-small text-muted">
        {t("DMC hotel:")} <span className="text-body">{row.dmcHotel || row.assigned?.replaces?.hotel_name || t("none")}</span>.{" "}
        {t("The AA hotel must be at the night's destination, with the same star rating as the DMC hotel.")}
      </p>
      <Field label={t("Search hotels")}>
        <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("Hotel name or code")} />
      </Field>
      <Field label={t("Hotel")}>
        <Select
          value={hotel}
          onChange={(e) => {
            setHotel(e.target.value);
            setRoom("");
          }}
          options={[{ value: "", label: hotels.isLoading ? t("Loading…") : t("Choose a hotel") }, ...options]}
        />
      </Field>
      <Field label={t("Room type")}>
        <Select
          value={room}
          disabled={!hotel}
          onChange={(e) => setRoom(e.target.value)}
          options={[{ value: "", label: t("Choose a room type") }, ...rooms.map((r) => ({ value: r.id, label: r.name }))]}
        />
      </Field>
      <Field label={t("Note (optional)")}>
        <Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
      </Field>
      {!hotel || !room ? <p className="text-xs text-muted">{t("Choose a hotel and a room type to save.")}</p> : null}
    </FormDrawer>
  );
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
