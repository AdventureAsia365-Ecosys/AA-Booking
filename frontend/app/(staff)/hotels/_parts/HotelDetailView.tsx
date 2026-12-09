"use client";
// app/(staff)/hotels/_parts/HotelDetailView.tsx — one hotel's page (AA-1325; UI audit S300 §3.2 `/hotels`: the drawer
// was a record page in a side panel, 880 x 2,178 px). Header (name, status, Sellable, code, stars, place), Edit /
// Deactivate | Activate (supply.write; activating needs supplier.activate too), tabs Overview (facts, CIS content,
// supplier photos, recent activity), Rooms (room types), Suppliers (the DMCs that sell it, AA-1153) and Rates (net
// rates under the suppliers' contracts, written on the supplier page → Rates). The list's drawer stays a quick look
// with a link here. Reads need supply.read.

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Ban, BedDouble, CalendarDays, Hash, MapPin, Pencil, Store } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { supplyApi, type HotelDetail } from "@/lib/api/supply";
import { recordSellable } from "@/lib/supplyReadiness";
import { Button, Code, DateText, EmptyState, ErrorState, PageFrame } from "@/ui";
import { DetailHeader, DetailSkeleton, MetaItem, useDetailTab } from "@/app/(staff)/_parts/DetailHeader";
import { Stars, supplyError } from "@/app/(staff)/_parts/supply";
import { RecentActivity } from "@/app/(staff)/_parts/RecentActivity";
import { SellableCell } from "@/app/(staff)/_parts/Sellable";
import { useRecordStatus } from "@/app/(staff)/_parts/useRecordStatus";
import { RecordStatusButton } from "@/app/(staff)/_parts/RecordStatusButton";
import { CisContentPanel, SupplierPhotos } from "@/app/(staff)/_parts/SupplyContent";
import { SupplierStatusBadge } from "@/app/(staff)/suppliers/_parts/shared";
import { HotelFormDrawer } from "./HotelFormDrawer";
import { HotelSuppliers } from "./HotelSuppliers";
import { HotelFacts, HotelRates, HotelRoomTypes } from "./HotelRecord";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./HotelDetailView.messages";

export const hotelHref = (h: { code: string }, suffix = "") => `/hotels/${encodeURIComponent(h.code)}${suffix}`;

export function HotelDetailView({ refParam }: { refParam: string }) {
  const t = useT(MSG);
  const ref = decodeURIComponent(refParam);
  const q = useQuery({ queryKey: ["hotel", ref], queryFn: () => supplyApi.hotel(ref) });
  const status = useRecordStatus();
  const [editing, setEditing] = useState(false);
  const tabs = hotelTabs(t, q.data);
  const [tab, setTab] = useDetailTab(tabs);

  if (q.isLoading) return <DetailSkeleton label={t("Loading hotel")} />;
  if (q.isError || !q.data) return <HotelLoadError error={q.error} onRetry={() => q.refetch()} />;

  const h = q.data;
  const sell = recordSellable({ status: h.status, rates_in_force: h.rates_in_force, room_type_count: h.room_type_count });
  return (
    <PageFrame bleed>
      <DetailHeader
        back={{ href: "/hotels", label: t("Hotels") }}
        name={h.name}
        badges={
          <>
            <SupplierStatusBadge status={h.status} />
            <SellableCell sellable={sell.sellable} reasons={sell.reasons} inline />
          </>
        }
        meta={<HotelMeta h={h} />}
        actions={status.canWrite && <HotelActions h={h} status={status} onEdit={() => setEditing(true)} />}
        tabs={tabs}
        activeTab={tab}
        onTab={setTab}
      />
      <div className="mx-auto max-w-[1440px] py-6 md:px-8">
        <InactiveNotice h={h} />
        <HotelTab tab={tab} h={h} canWrite={status.canWrite} />
      </div>
      {editing && <HotelFormDrawer hotel={h} onClose={() => setEditing(false)} />}
      {status.dialogs}
    </PageFrame>
  );
}

function HotelLoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const t = useT(MSG);
  const code = error instanceof ApiError ? error.status : 0;
  return (
    <PageFrame width="full">
      {code === 404 ? (
        <EmptyState
          icon={<BedDouble size={30} />}
          title={t("Hotel not found")}
          description={t("The link may be wrong, or the code was mistyped.")}
          action={<Link href="/hotels" className="text-type-small font-semibold text-accent-deep hover:underline">{t("Back to hotels")}</Link>}
        />
      ) : code === 403 ? (
        <EmptyState title={t("You do not have access to hotels")} description={t("Your Booking role cannot read supply records.")} />
      ) : (
        <ErrorState message={supplyError(error, t("Could not load the hotel.")) ?? ""} onRetry={onRetry} />
      )}
    </PageFrame>
  );
}

/** The header's meta row: code, stars, the CIS place, the supplier that first listed it, when it was added. */
function HotelMeta({ h }: { h: HotelDetail }) {
  const t = useT(MSG);
  const place = h.destination ? `${h.destination.name}, ${h.country_name ?? h.destination.country}` : h.country_name;
  return (
    <>
      <MetaItem icon={<Hash size={14} />}>
        <Code>{h.code}</Code>
      </MetaItem>
      {h.star_rating ? (
        <MetaItem icon={<span aria-hidden="true" />}>
          <Stars value={h.star_rating} />
        </MetaItem>
      ) : null}
      {place && <MetaItem icon={<MapPin size={14} />}>{place}</MetaItem>}
      <MetaItem icon={<Store size={14} />}>
        {t("First listed by")}{" "}
        <Link href={`/suppliers/${encodeURIComponent(h.supplier_code)}`} className="font-medium text-accent-deep hover:underline">
          {h.supplier_name}
        </Link>
      </MetaItem>
      <MetaItem icon={<CalendarDays size={14} />}>
        {t("Added on")} <DateText value={h.created_at} />
      </MetaItem>
    </>
  );
}

function HotelTab({ tab, h, canWrite }: { tab: string; h: HotelDetail; canWrite: boolean }) {
  switch (tab) {
    case "rooms":
      return <HotelRoomTypes h={h} canWrite={canWrite} />;
    case "suppliers":
      return (
        <div className="rounded-lg border border-line bg-card p-4">
          <HotelSuppliers h={h} canWrite={canWrite} />
        </div>
      );
    case "rates":
      return <HotelRates h={h} />;
    default:
      return (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <div className="flex min-w-0 flex-col gap-5">
            <HotelFacts h={h} />
            <CisContentPanel content={h.content} />
            <SupplierPhotos kind="hotel" recordRef={h.code} recordActive={h.status === "active"} canWrite={canWrite} />
          </div>
          <div className="flex min-w-0 flex-col gap-5">
            <RecentActivity items={h.recent_activity} auditEntityId={h.id} labelTypes={["hotel_room_type", "supplier_rate"]} testId="hotel-activity" />
          </div>
        </div>
      );
  }
}

/** Edit, and Activate / Deactivate (activating needs supplier.activate too: RecordStatusButton). */
function HotelActions({ h, status, onEdit }: { h: HotelDetail; status: ReturnType<typeof useRecordStatus>; onEdit: () => void }) {
  const t = useT(MSG);
  return (
    <>
      <Button variant="secondary" onClick={onEdit}>
        <Pencil size={14} /> {t("Edit hotel")}
      </Button>
      <RecordStatusButton status={status} kind="hotel" record={{ code: h.code, name: h.name }} active={h.status === "active"} />
    </>
  );
}

/** The page's tabs, with the counts once the hotel has loaded. */
function hotelTabs(t: Translator<typeof MSG.en>, h?: HotelDetail) {
  return [
    { key: "overview", label: t("Overview") },
    { key: "rooms", label: t("Rooms"), count: h?.room_types.length },
    { key: "suppliers", label: t("Suppliers"), count: h?.suppliers?.length },
    { key: "rates", label: t("Rates"), count: h?.rates_in_force },
  ];
}

function InactiveNotice({ h }: { h: HotelDetail }) {
  const t = useT(MSG);
  if (h.status !== "inactive") return null;
  return (
    <div role="status" className="mb-5 flex flex-wrap items-center gap-2 rounded-lg border border-line bg-panel px-4 py-3 text-type-small text-body">
      <Ban size={15} /> {t("This hotel is inactive: it stays on record, but proposals cannot newly book its rooms.")}
    </div>
  );
}
