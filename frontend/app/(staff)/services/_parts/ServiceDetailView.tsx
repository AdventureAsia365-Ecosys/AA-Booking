"use client";
// app/(staff)/services/_parts/ServiceDetailView.tsx — one service (W2, AA-823; Figma ACTIVITY DETAILS 07): header
// (title, status, code, type, place), Edit / Deactivate | Activate (supply.write), tabs Overview (facts, supplier,
// recent activity) and Rates (net rates under the supplier's contracts; written on the supplier page → Rates).
// AA-835: Overview also shows the customer content CIS published (read-only, "Edit in CIS"; hidden until CIS serves
// it) and the supplier photos (upload / usage rights / remove with supply.write).
// "Used in" (proposal items booking it) arrives with the proposal reports. Reads need supply.read.
// AA-1326: the header says whether the service sells today (Sellable, or what stops it); AA-1324 / AA-1325: Recent
// activity shows the newest 5 rows with "Open in audit log".

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Activity as ActivityIcon, Ban, CalendarDays, Hash, MapPin, Pencil, Tag } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { supplyApi, type ServiceDetail } from "@/lib/api/supply";
import { PageFrame, Button, Code, DateText, EmptyState, ErrorState, FromCisTag, Section } from "@/ui";
import { DetailHeader, DetailSkeleton, Fact, FactGrid, MetaItem, useDetailTab } from "@/app/(staff)/_parts/DetailHeader";
import { RatesTable, SERVICE_TYPE_LABEL, UNIT_LABEL } from "@/app/(staff)/_parts/supply";
import { useRecordStatus } from "@/app/(staff)/_parts/useRecordStatus";
import { RecordStatusButton } from "@/app/(staff)/_parts/RecordStatusButton";
import { SupplierStatusBadge } from "@/app/(staff)/suppliers/_parts/shared";
import { CisContentPanel, SupplierPhotos } from "@/app/(staff)/_parts/SupplyContent";
import { RecentActivity } from "@/app/(staff)/_parts/RecentActivity";
import { SellableCell } from "@/app/(staff)/_parts/Sellable";
import { serviceSellable } from "./ServicesView";
import { ServiceFormDrawer } from "./ServiceFormDrawer";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./ServiceDetailView.messages";

export function ServiceDetailView({ refParam }: { refParam: string }) {
  const t = useT(MSG);
  const tx = useTx();
  const ref = decodeURIComponent(refParam);
  const q = useQuery({ queryKey: ["service", ref], queryFn: () => supplyApi.service(ref) });
  const status = useRecordStatus();
  const [editing, setEditing] = useState(false);
  const tabs = [
    { key: "overview", label: t("Overview") },
    { key: "rates", label: t("Rates"), count: q.data?.rates_in_force },
  ];
  const [tab, setTab] = useDetailTab(tabs);

  if (q.isLoading) return <DetailSkeleton label={t("Loading service")} />;
  if (q.isError || !q.data) {
    const code = q.error instanceof ApiError ? q.error.status : 0;
    return (
      <PageFrame width="full">
        {code === 404 ? (
          <EmptyState
            icon={<ActivityIcon size={30} />}
            title={t("Service not found")}
            description={t("The link may be wrong, or the code was mistyped.")}
            action={<Link href="/services" className="text-[13px] font-semibold text-accent-deep hover:underline">{t("Back to services")}</Link>}
          />
        ) : code === 403 ? (
          <EmptyState title={t("You do not have access to services")} description={t("Your Booking role cannot read supply records.")} />
        ) : (
          <ErrorState message={(q.error as Error)?.message ?? t("Could not load the service.")} onRetry={() => q.refetch()} />
        )}
      </PageFrame>
    );
  }

  const s = q.data;
  return (
    <PageFrame bleed>
      <DetailHeader
        back={{ href: "/services", label: t("Services") }}
        name={s.title}
        badges={
          <>
            <SupplierStatusBadge status={s.status} />
            <SellableCell {...serviceSellable(s)} inline />
          </>
        }
        meta={
          <>
            <MetaItem icon={<Hash size={14} />}>
              <Code>{s.code}</Code>
            </MetaItem>
            <MetaItem icon={<Tag size={14} />}>
              {tx(SERVICE_TYPE_LABEL[s.service_type])} · {tx(UNIT_LABEL[s.unit])}
            </MetaItem>
            {(s.destination || s.country_name) && (
              <MetaItem icon={<MapPin size={14} />}>{s.destination ? `${s.destination.name}, ${s.country_name ?? s.destination.country}` : s.country_name}</MetaItem>
            )}
            <MetaItem icon={<CalendarDays size={14} />}>
              {t("Added on")} <DateText value={s.created_at} />
            </MetaItem>
          </>
        }
        actions={
          status.canWrite && (
            <>
              <Button variant="secondary" onClick={() => setEditing(true)}>
                <Pencil size={14} /> {t("Edit service")}
              </Button>
              <RecordStatusButton status={status} kind="service" record={{ code: s.code, name: s.title }} active={s.status === "active"} />
            </>
          )
        }
        tabs={tabs}
        activeTab={tab}
        onTab={setTab}
      />
      <div className="mx-auto max-w-[1440px] py-6 md:px-8">
        {s.status === "inactive" && (
          <div role="status" className="mb-5 flex flex-wrap items-center gap-2 rounded-lg border border-line bg-panel px-4 py-3 text-[13px] text-body">
            <Ban size={15} /> {t("This service is inactive: it stays on record, but proposals cannot newly book it.")}
          </div>
        )}
        {tab === "overview" && <Overview s={s} canWrite={status.canWrite} />}
        {tab === "rates" && <Rates s={s} />}
      </div>
      {editing && <ServiceFormDrawer service={s} onClose={() => setEditing(false)} />}
      {status.dialogs}
    </PageFrame>
  );
}

function Overview({ s, canWrite }: { s: ServiceDetail; canWrite: boolean }) {
  const t = useT(MSG);
  const tx = useTx();
  const minutes = s.duration_minutes;
  const duration = minutes == null ? "—" : minutes >= 60 ? `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ""}` : `${minutes} min`;
  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="flex min-w-0 flex-col gap-5">
        <Section title={t("Overview")}>
          <FactGrid>
            <Fact label={t("Type")}>{tx(SERVICE_TYPE_LABEL[s.service_type])}</Fact>
            <Fact label={t("Rates are")}>{tx(UNIT_LABEL[s.unit])}</Fact>
            <Fact label={t("City / place")}>
              {s.destination ? (
                <span className="inline-flex flex-wrap items-center gap-2">
                  {s.destination.name} <FromCisTag />
                </span>
              ) : s.destination_id ? (
                <span className="text-muted">{t("Set, but the CIS catalog cannot be read right now")}</span>
              ) : (
                "—"
              )}
            </Fact>
            <Fact label={t("Country")}>{s.country_name ?? "—"}</Fact>
            <Fact label={t("Max group size")}>{s.max_group_size ?? "—"}</Fact>
            <Fact label={t("Duration")}>{duration}</Fact>
            <Fact label={t("Inclusions")} wide>
              {s.inclusions.length ? s.inclusions.join(", ") : "—"}
            </Fact>
            <Fact label={t("CIS catalog reference")}>{s.source_id ? <Code>{s.source_id}</Code> : "—"}</Fact>
            <Fact label={t("Customer-facing text")}>
              <span className="text-muted">{t("Written in CIS (not in Booking).")}</span>
            </Fact>
            <Fact label={t("Internal notes")} wide>
              {s.internal_notes ? <span className="whitespace-pre-line">{tx(s.internal_notes)}</span> : <span className="text-muted">{t("None")}</span>}
            </Fact>
          </FactGrid>
        </Section>
        <CisContentPanel content={s.content} />
        <SupplierPhotos kind="service" recordRef={s.code} recordActive={s.status === "active"} canWrite={canWrite} />
      </div>
      <div className="flex min-w-0 flex-col gap-5">
        <Section title={t("Supplier")}>
          <FactGrid>
            <Fact label={t("Supplier")} wide>
              <Link href={`/suppliers/${encodeURIComponent(s.supplier_code)}`} className="font-medium text-accent-deep hover:underline">
                {s.supplier_name}
              </Link>{" "}
              <Code>{s.supplier_code}</Code>
            </Fact>
          </FactGrid>
        </Section>
        <RecentActivity items={s.recent_activity} auditEntityId={s.id} labelTypes={["supplier_rate"]} testId="service-activity" />
      </div>
    </div>
  );
}

function Rates({ s }: { s: ServiceDetail }) {
  const t = useT(MSG);
  const rates = useQuery({ queryKey: ["rates", "service", s.code], queryFn: () => supplyApi.serviceRates(s.code) });
  return (
    <Section padded={false} className="p-4" title={t("Net rates")} description={t("Entered under the supplier's contracts; fixed once a contract is published.")}>
      <RatesTable
        tableId="service-rates"
        rates={rates.data?.items ?? []}
        loading={rates.isLoading}
        error={rates.isError ? (rates.error as Error).message : null}
        onRetry={() => rates.refetch()}
        showTarget={false}
        showContract
        emptyTitle={t("No rates yet")}
        emptyDescription={t("Rates are entered under a contract on the supplier page ({0} → Rates).", s.supplier_name)}
      />
    </Section>
  );
}
