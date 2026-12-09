"use client";
// app/(staff)/hotels/_parts/HotelDrawer.tsx — the hotel quick look from the Hotels list (?hotel=HTL-…, so the link can
// be shared). AA-1325 (UI audit S300 §3.2: the drawer was an 880 x 2,178 px record page with 9 sections and 3 forms):
// at most one screen now — status, Sellable and what stops it, the place, style and check-in times, the room type /
// rate / supplier counts, then "Open hotel page" (/hotels/[code]: facts, rooms, suppliers, rates, activity) and Edit
// (supply.write). Customer-facing description and photos are CIS content (ADR 0004a).

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Pencil } from "lucide-react";
import { supplyApi, type HotelDetail } from "@/lib/api/supply";
import { recordSellable } from "@/lib/supplyReadiness";
import { Button, Code, Drawer, ErrorState, FromCisTag, Skeleton } from "@/ui";
import { Fact, FactGrid } from "@/app/(staff)/_parts/DetailHeader";
import { Stars, supplyError } from "@/app/(staff)/_parts/supply";
import { hotelStyleText } from "@/app/(staff)/_parts/supplyLabels";
import { SellableCell } from "@/app/(staff)/_parts/Sellable";
import { useRecordStatus } from "@/app/(staff)/_parts/useRecordStatus";
import { SupplierStatusBadge } from "@/app/(staff)/suppliers/_parts/shared";
import { HotelFormDrawer } from "./HotelFormDrawer";
import { hotelHref } from "./HotelDetailView";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./HotelDrawer.messages";

export function HotelDrawer({ hotelRef, onClose }: { hotelRef: string; onClose: () => void }) {
  const tr = useT(MSG);
  const q = useQuery({ queryKey: ["hotel", hotelRef], queryFn: () => supplyApi.hotel(hotelRef) });
  const status = useRecordStatus();
  const [editing, setEditing] = useState(false);
  const h = q.data;
  return (
    <Drawer
      open
      onClose={onClose}
      title={h ? h.name : tr("Hotel")}
      width={520}
      footer={h && <QuickLookActions h={h} canWrite={status.canWrite} onEdit={() => setEditing(true)} />}
    >
      {q.isLoading ? (
        <div className="flex flex-col gap-3" aria-label={tr("Loading hotel")}>
          <Skeleton w="60%" h={18} />
          <Skeleton h={120} />
        </div>
      ) : q.isError || !h ? (
        <ErrorState message={supplyError(q.error, tr("Could not load the hotel.")) ?? ""} onRetry={() => q.refetch()} />
      ) : (
        <QuickLook h={h} />
      )}
      {editing && h && <HotelFormDrawer hotel={h} onClose={() => setEditing(false)} />}
    </Drawer>
  );
}

function QuickLookActions({ h, canWrite, onEdit }: { h: HotelDetail; canWrite: boolean; onEdit: () => void }) {
  const tr = useT(MSG);
  const router = useRouter();
  return (
    <div className="flex flex-wrap justify-end gap-2">
      {canWrite && (
        <Button variant="secondary" onClick={onEdit}>
          <Pencil size={14} /> {tr("Edit")}
        </Button>
      )}
      <Button variant="primary" onClick={() => router.push(hotelHref(h))}>
        {tr("Open hotel page")} <ArrowRight size={14} />
      </Button>
    </div>
  );
}

/** The one-screen look: status, Sellable and why not, the place and times, the counts. */
function QuickLook({ h }: { h: HotelDetail }) {
  const tr = useT(MSG);
  const tx = useTx();
  const time = (v: string | null) => (v ? v.slice(0, 5) : "—");
  return (
    <div className="flex flex-col gap-5" data-testid="hotel-quick-view">
      <div className="flex flex-wrap items-center gap-2 text-type-small text-body">
        <SupplierStatusBadge status={h.status} />
        <Code>{h.code}</Code>
        <Stars value={h.star_rating} />
        <span>
          {tr("via")}{" "}
          <Link href={`/suppliers/${encodeURIComponent(h.supplier_code)}`} className="font-medium text-accent-deep hover:underline">
            {h.supplier_name}
          </Link>
        </span>
      </div>
      <SellableCell {...recordSellable({ status: h.status, rates_in_force: h.rates_in_force, room_type_count: h.room_type_count })} />
      <FactGrid>
        <Fact label={tr("City / place")}>
          {h.destination ? (
            <span className="inline-flex flex-wrap items-center gap-2">
              {h.destination.name} <FromCisTag />
            </span>
          ) : (
            (h.country_name ?? "—")
          )}
        </Fact>
        <Fact label={tr("Style")}>{h.hotel_style ? tx(hotelStyleText(h.hotel_style)) : "—"}</Fact>
        <Fact label={tr("Check-in / check-out")}>
          {time(h.check_in_time)} / {time(h.check_out_time)}
        </Fact>
        <Fact label={tr("Room types")}>
          <span className="bk-tabular">{h.room_type_count}</span>
        </Fact>
        <Fact label={tr("Rates in force")}>
          <span className="bk-tabular">{h.rates_in_force}</span>
        </Fact>
        <Fact label={tr("Suppliers")}>
          <span className="bk-tabular">{h.suppliers?.length ?? 1}</span>
        </Fact>
      </FactGrid>
      <p className="text-xs text-muted">{tr("Facts, rooms, suppliers, rates and activity are on the hotel page.")}</p>
    </div>
  );
}
