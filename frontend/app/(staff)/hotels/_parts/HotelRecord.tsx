"use client";
// app/(staff)/hotels/_parts/HotelRecord.tsx — the parts of one hotel's record (AA-823, bk-010; AA-1325 moved them from
// the hotel drawer to the hotel page /hotels/[code], UI audit S300 §3.2: the drawer was an 880 x 2,178 px record page):
// facts, room types (add / edit / deactivate with supply.write) and the net rates entered under the suppliers' contracts
// (read here; written on the supplier page → Rates). Customer-facing description and photos are CIS content (ADR 0004a).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BedDouble, Pencil, Plus } from "lucide-react";
import { supplyApi, type HotelDetail, type RoomType } from "@/lib/api/supply";
import { Button, FromCisTag, Pill, Section, useToast } from "@/ui";
import { Fact, FactGrid } from "@/app/(staff)/_parts/DetailHeader";
import { RatesTable, Stars, supplyError } from "@/app/(staff)/_parts/supply";
import { hotelStyleText } from "@/app/(staff)/_parts/supplyLabels";
import { RoomTypeDrawer } from "./RoomTypeDrawer";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./HotelRecord.messages";

export function HotelFacts({ h }: { h: HotelDetail }) {
  const tr = useT(MSG);
  const tx = useTx();
  const time = (t: string | null) => (t ? t.slice(0, 5) : "—");
  return (
    <Section title={tr("Facts")}>
        <FactGrid>
          <Fact label={tr("Style")}>{h.hotel_style ? tx(hotelStyleText(h.hotel_style)) : "—"}</Fact>
          <Fact label={tr("Star rating")}>
            <Stars value={h.star_rating} />
          </Fact>
          <Fact label={tr("City / place")}>
            {h.destination ? (
              <span className="inline-flex flex-wrap items-center gap-2">
                {h.destination.name} <FromCisTag />
              </span>
            ) : h.destination_id ? (
              <span className="text-muted">{tr("Set, but the CIS catalog cannot be read right now")}</span>
            ) : (
              "—"
            )}
          </Fact>
          <Fact label={tr("Country")}>{h.country_name ?? "—"}</Fact>
          <Fact label={tr("Street address")} wide>
            {h.address ?? "—"}
          </Fact>
          <Fact label={tr("Geo point")}>{h.latitude != null ? `${h.latitude}, ${h.longitude}` : "—"}</Fact>
          <Fact label={tr("Check-in / check-out")}>
            {time(h.check_in_time)} / {time(h.check_out_time)}
          </Fact>
          <Fact label={tr("Amenities")} wide>
            {h.amenities.length ? (
              <span className="inline-flex flex-wrap gap-1">
                {h.amenities.map((a) => (
                  <span key={a} className="rounded-full border border-line bg-panel px-2 py-0.5 text-type-caption font-medium text-body">
                    {a}
                  </span>
                ))}
              </span>
            ) : (
              "—"
            )}
          </Fact>
          <Fact label={tr("Staff links")} wide>
            {h.links.length ? (
              <span className="flex flex-col gap-1">
                {h.links.map((l) => (
                  <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer" className="break-all text-accent-deep hover:underline">
                    {tx(l.label)}
                  </a>
                ))}
              </span>
            ) : (
              "—"
            )}
          </Fact>
          <Fact label={tr("Internal notes")} wide>
            {h.internal_notes ? <span className="whitespace-pre-line">{tx(h.internal_notes)}</span> : <span className="text-muted">{tr("None")}</span>}
          </Fact>
          <Fact label={tr("Description")} wide>
            <span className="text-muted">{tr("Written in CIS from these facts and the rights-cleared photos (not in Booking).")}</span>
          </Fact>
        </FactGrid>
    </Section>
  );
}

export function HotelRoomTypes({ h, canWrite }: { h: HotelDetail; canWrite: boolean }) {
  const tr = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const [drawer, setDrawer] = useState<{ room?: RoomType } | null>(null);
  const toggle = useMutation({
    mutationFn: (r: RoomType) => supplyApi.updateRoomType(r.id, { status: r.status === "active" ? "inactive" : "active" }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["hotel"] });
      qc.invalidateQueries({ queryKey: ["hotels"] });
      toast.success(`${r.name} ${r.status === "active" ? "activated" : "deactivated"}.`);
    },
    onError: (err) => toast.error(supplyError(err) ?? tr("Could not change the room type.")),
  });
  return (
    <Section
      title={tr("Room types ({0})", h.room_types.length)}
      actions={
        canWrite &&
        h.status === "active" && (
          <Button size="sm" variant="primary" onClick={() => setDrawer({})}>
            <Plus size={13} /> {tr("Add room type")}
          </Button>
        )
      }
    >
      {h.room_types.length === 0 ? (
        <p className="rounded-lg border border-dashed border-line px-4 py-5 text-center text-type-small text-muted">
          {tr("No room types yet.{0}", canWrite ? tr(" Add the rooms this hotel sells; rates are entered per room type.") : "")}
        </p>
      ) : (
        <ul className="divide-y divide-line2 rounded-lg border border-line bg-card">
          {h.room_types.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <span className="flex min-w-0 items-start gap-3">
                <BedDouble size={16} className="mt-0.5 shrink-0 text-muted2" />
                <span className="min-w-0">
                  <span className="block text-type-small font-medium text-ink">{r.name}</span>
                  <span className="text-xs text-muted">
                    {tr("{0}{1} · {2} rate{3} in force", r.max_occupancy ? tr("Up to {0}", r.max_occupancy) : tr("Occupancy not set"), r.bed_types.length ? ` · ${r.bed_types.join(", ")}` : "", r.rates_in_force, r.rates_in_force === 1 ? "" : "s")}
                  </span>
                </span>
              </span>
              <span className="flex items-center gap-2">
                {r.status === "inactive" && <Pill tone="neutral">{tr("Inactive")}</Pill>}
                {canWrite && (
                  <>
                    <Button size="sm" variant="ghost" onClick={() => setDrawer({ room: r })} ariaLabel={tr("Edit {0}", r.name)}>
                      <Pencil size={13} />
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => toggle.mutate(r)} disabled={toggle.isPending}>
                      {r.status === "active" ? tr("Deactivate") : tr("Activate")}
                    </Button>
                  </>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      {drawer && <RoomTypeDrawer hotelRef={h.code} room={drawer.room} onClose={() => setDrawer(null)} />}
    </Section>
  );
}

export function HotelRates({ h }: { h: HotelDetail }) {
  const tr = useT(MSG);
  const rates = useQuery({ queryKey: ["rates", "hotel", h.code], queryFn: () => supplyApi.hotelRates(h.code) });
  return (
    <Section padded={false} className="p-4" title={tr("Net rates")}>
      <RatesTable
        tableId="hotel-rates"
        rates={rates.data?.items ?? []}
        loading={rates.isLoading}
        error={rates.isError ? (rates.error as Error).message : null}
        onRetry={() => rates.refetch()}
        showContract
        emptyTitle={tr("No rates yet")}
        emptyDescription={tr("Rates are entered under a contract on the supplier page ({0} → Rates).", h.supplier_name)}
      />
    </Section>
  );
}
