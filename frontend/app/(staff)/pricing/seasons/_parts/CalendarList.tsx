"use client";
// app/(staff)/pricing/seasons/_parts/CalendarList.tsx — the season calendars as a list (AA-1091; split out of
// SeasonsView.tsx by AA-1320). The calendars with a range, a waiting change or another default season than low stay in
// view; the empty ones the catalog sync made (nearly all of them) sit in a closed fold, most tours first. With
// `?approvable=me` (the My work tile) one table shows every calendar the viewer has to approve, without a fold.

import type { UseQueryResult } from "@tanstack/react-query";
import type { SeasonCalendar, SeasonCalendarList } from "@/lib/api/priceVersions";
import { splitCalendars } from "@/lib/seasonTimeline";
import { DataTable, FilterBar, Fold, Pill, Section, useT, type ColumnDef } from "@/ui";
import { SEASON_TONE } from "@/ui/booking/priceVersions";
import { S, type SeasonMessage } from "./messages";

export function SeasonPill({ code }: { code: string }) {
  const t = useT(S);
  return <Pill tone={SEASON_TONE[code] ?? "neutral"}>{t(`season_${code}` as SeasonMessage) as string}</Pill>;
}

function ApprovableFilter() {
  const t = useT(S);
  return (
    <FilterBar
      selects={[
        {
          key: "approvable",
          label: t("filterShow"),
          allLabel: t("allChanges"),
          options: [{ value: "me", label: t("onlyMine") }],
          width: 230,
        },
      ]}
    />
  );
}

function useColumns(mine: boolean): ColumnDef<SeasonCalendar, unknown>[] {
  const t = useT(S);
  const approvableColumn: ColumnDef<SeasonCalendar, unknown> = {
    id: "approvable",
    header: t("colApprovable"),
    accessorFn: (r) => r.approvable ?? 0,
  };
  return [
    { id: "name", header: t("colName"), accessorFn: (r) => r.name, cell: ({ row }) => <span className="break-words font-medium text-ink">{row.original.name}</span> },
    {
      id: "owner",
      header: t("colOwner"),
      accessorFn: (r) => r.owner_kind,
      cell: ({ row }) => t(`owner_${row.original.owner_kind}` as SeasonMessage) as string,
    },
    { id: "default", header: t("colDefault"), accessorFn: (r) => r.default_season, cell: ({ row }) => <SeasonPill code={row.original.default_season} /> },
    { id: "ranges", header: t("colRanges"), accessorFn: (r) => r.ranges },
    { id: "waiting", header: t("colWaiting"), accessorFn: (r) => r.waiting + (r.pending_default_season ? 1 : 0) },
    ...(mine ? [approvableColumn] : []),
    { id: "plans", header: t("colPlans"), accessorFn: (r) => r.plans },
  ];
}

export function CalendarList({ list, mine, items, onOpen }: {
  list: UseQueryResult<SeasonCalendarList, Error>;
  mine: boolean;
  items: SeasonCalendar[];
  onOpen: (id: string) => void;
}) {
  const t = useT(S);
  const columns = useColumns(mine);
  const { used, empty } = mine ? { used: items, empty: [] } : splitCalendars(items);
  const table = { columns, getRowId: (r: SeasonCalendar) => r.id, onRowClick: (r: SeasonCalendar) => onOpen(r.id), tableMinWidth: 640 };
  return (
    <Section>
      <DataTable<SeasonCalendar>
        {...table}
        filters={<ApprovableFilter />}
        tableId="season-calendars"
        data={used}
        loading={list.isLoading}
        error={list.isError ? list.error.message : null}
        onRetry={() => list.refetch()}
        emptyTitle={t(empty.length ? "allEmptyTitle" : "emptyTitle")}
        emptyDescription={t(empty.length ? "allEmptyHint" : "emptyHint")}
      />
      {empty.length > 0 && (
        <Fold label={t("emptyFold", empty.length) as string} testId="empty-calendars">
          <DataTable<SeasonCalendar> {...table} tableId="season-calendars-empty" data={empty} />
        </Fold>
      )}
    </Section>
  );
}
