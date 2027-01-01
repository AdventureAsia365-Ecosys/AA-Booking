"use client";
// app/(staff)/pricing/holiday-events/_parts/HolidayEventsView.tsx — Pricing → Holiday events (AA-1091, bk-055, root
// ADR 0005b d4). Holidays per country and year, entered as data each year (no holiday date is ever written in code):
// filters by country and year, each event with its dates, its state and how many season calendars follow it, the
// maker-checker buttons (ui/booking/priceVersions.ts; the API decides), and a drawer to propose a new one (the code is
// made from the name and stays the same every year). Text in ../../seasons/_parts/messages.ts (one catalogue for the
// two season pages); own language switch.
// AA-1241 (S300 UI audit P2-08, decision D4): the drawer is the Booking ProposeFormDrawer (the one maker-checker style
// of Pricing); its reason is the drawer's required reason field.
// AA-1320: "Copy last year" (CopyYearDrawer.tsx) proposes last year's events for another year, one proposal each.

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CopyPlus, Plus } from "lucide-react";
import { seasonsApi, type ChangeAction, type HolidayEvent } from "@/lib/api/priceVersions";
import {
  Button,
  DataTable,
  DateField,
  Field,
  FilterBar,
  ProposeFormDrawer,
  Input,
  PageFrame,
  Pill,
  Section,
  Select,
  useCan,
  useT,
  useToast,
  useUrlFilters,
  type ColumnDef,
} from "@/ui";
import { CHANGE_TONE, eventCode } from "@/ui/booking/priceVersions";
import { REASON_MAX } from "@/ui/booking/proposePricing";
import { useThisYear, yearChoices } from "@/ui/booking/useThisYear";

/** AA-1190: the states of an event waiting for a second person (backend seasons_admin.state: pending, ending). */
const WAITING_STATES: readonly string[] = ["pending", "ending"];
import { ChangeButtons, ChangePendingBand, useWho } from "../../seasons/_parts/SeasonsView";
import { S, type SeasonMessage } from "../../seasons/_parts/messages";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { CopyYearDrawer } from "./CopyYearDrawer";

function errorText(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

function NewEventDrawer({ countries, onClose }: { countries: { iso2: string; name: string }[]; onClose: () => void }) {
  const t = useT(S);
  const toast = useToast();
  const qc = useQueryClient();
  const [country, setCountry] = useState("");
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const propose = useMutation({
    mutationFn: (reason: string) =>
      seasonsApi.proposeEvent({
        country_iso2: country,
        code: code || eventCode(name),
        name: name.trim(),
        date_from: first,
        date_to: last,
        reason: reason.trim(),
      }),
    onSuccess: () => {
      toast.success(t("proposed"));
      qc.invalidateQueries({ queryKey: ["holiday-events"] });
      onClose();
    },
  });
  return (
    <ProposeFormDrawer
      onClose={onClose}
      title={t("newEvent")}
      objectLabel={country ? t("country") : undefined}
      object={countries.find((c) => c.iso2 === country)?.name}
      reason={{ required: true, label: t("reasonLabel"), placeholder: t("reasonBody"), maxLength: REASON_MAX }}
      busy={propose.isPending}
      dirty={!!(country || name || code || first || last)}
      error={propose.error ? errorText(propose.error, t("failed")) : null}
      onSubmit={({ reason }) => propose.mutate(reason)}
    >
      <Field label={t("country")} required>
        <Select value={country} onChange={(e) => setCountry(e.target.value)}>
          <option value="">—</option>
          {countries.map((c) => (
            <option key={c.iso2} value={c.iso2}>
              {c.name}
            </option>
          ))}
        </Select>
      </Field>
      <Field label={t("eventName")} required>
        <Input maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label={t("eventCode")} hint={t("eventCodeHint")}>
        <Input maxLength={40} value={code} placeholder={name ? eventCode(name) : ""} onChange={(e) => setCode(e.target.value.trim().toLowerCase())} />
      </Field>
      <Field label={t("firstDay")} required>
        <DateField value={first} onChange={setFirst} aria-label={t("firstDay")} />
      </Field>
      <Field label={t("lastDay")} required>
        <DateField value={last} min={first || undefined} onChange={setLast} aria-label={t("lastDay")} />
      </Field>
    </ProposeFormDrawer>
  );
}

/** The events of the page's filters. AA-1190: `?state=waiting`: only the events waiting for a second person (proposed,
 *  or removal asked: state pending / ending). `?approvable=me` (the My work tile "Holiday events to approve"): only
 *  the waiting changes the viewer may approve (never their own proposal or removal request, unless the business owner
 *  may approve her own proposal), the server's filter and the tile's own count. */
function useEvents() {
  const { get } = useUrlFilters();
  const country = get("country") || undefined;
  const yearText = get("year");
  const year = yearText ? Number(yearText) : undefined;
  const waitingOnly = get("state") === "waiting";
  const approvable = get("approvable") === "me" ? ("me" as const) : undefined;
  const list = useQuery({
    queryKey: ["holiday-events", country, year, approvable],
    queryFn: () => seasonsApi.events(country, year, approvable),
  });
  const rows = useMemo(
    () => (list.data?.items ?? []).filter((e) => !waitingOnly || WAITING_STATES.includes(e.state)),
    [list.data, waitingOnly],
  );
  return { list, rows };
}

/** The page's two drawers and the buttons that open them (only with season.write). */
function useProposals(countries: { iso2: string; name: string }[]) {
  const t = useT(S);
  const canWrite = useCan("season.write");
  const { get, setMany } = useUrlFilters();
  const [drawer, setDrawer] = useState<"new" | "copy" | null>(null);
  const close = () => setDrawer(null);
  const copy = canWrite && (
    <Button size="sm" variant="secondary" onClick={() => setDrawer("copy")}>
      <CopyPlus size={13} /> {t("copyLast")}
    </Button>
  );
  /** Show what was just sent: the band only holds the rows of the page's filters. */
  const showSent = (year: number, sent: string[]) =>
    setMany({
      year: String(year), state: null, approvable: null,
      country: sent.every((c) => c === get("country")) ? get("country") : null,
    });
  return {
    copy,
    actions: canWrite && (
      <>
        {copy}
        <Button size="sm" variant="primary" onClick={() => setDrawer("new")}>
          <Plus size={13} /> {t("newEvent")}
        </Button>
      </>
    ),
    drawers: (
      <>
        {drawer === "new" && <NewEventDrawer countries={countries} onClose={close} />}
        {drawer === "copy" && (
          <CopyYearDrawer initialCountry={get("country")} onClose={close} onPropose={() => setDrawer("new")} onSent={showSent} />
        )}
      </>
    ),
  };
}

function HolidayEvents() {
  const t = useT(S);
  const { formatDay } = useBookingFormat();
  const toast = useToast();
  const qc = useQueryClient();
  const who = useWho();
  const { list, rows } = useEvents();
  const proposals = useProposals(list.data?.countries ?? []);
  const act = useMutation({
    mutationFn: ({ id, action, reason }: { id: string; action: ChangeAction; reason?: string }) =>
      seasonsApi.decideEvent(id, action, reason),
    onSuccess: () => {
      toast.success(t("done"));
      qc.invalidateQueries({ queryKey: ["holiday-events"] });
      qc.invalidateQueries({ queryKey: ["season-calendars"] }); // AA-1320: festive days on Pricing > Seasons follow it
    },
    onError: (err) => toast.error(errorText(err, t("failed"))),
  });
  const thisYear = useThisYear();
  const eventText = (r: HolidayEvent) => `${r.name} (${r.country_iso2}): ${t("fromTo", formatDay(r.date_from), formatDay(r.date_to))}`;
  const columns: ColumnDef<HolidayEvent, unknown>[] = [
    { id: "country", header: t("colCountry"), accessorFn: (r) => r.country_iso2 },
    {
      id: "event",
      header: t("colEvent"),
      accessorFn: (r) => r.name,
      cell: ({ row }) => (
        <span className="flex min-w-0 flex-col">
          <span className="break-words font-medium text-ink">{row.original.name}</span>
          <span className="text-xs text-muted">{row.original.code}</span>
        </span>
      ),
    },
    { id: "year", header: t("colYear"), accessorFn: (r) => r.year },
    {
      id: "dates",
      header: t("colDates"),
      accessorFn: (r) => r.date_from,
      cell: ({ row }) => t("fromTo", formatDay(row.original.date_from), formatDay(row.original.date_to)),
    },
    {
      id: "state",
      header: t("colState"),
      accessorFn: (r) => r.state,
      cell: ({ row }) => (
        <span className="flex flex-col items-start gap-1.5">
          <Pill tone={CHANGE_TONE[row.original.state] ?? "neutral"}>{t(`state_${row.original.state}` as SeasonMessage) as string}</Pill>
          <ChangeButtons
            item={row.original}
            label={eventText(row.original)}
            objectLabel={t("holidayLabel") as string}
            busy={act.isPending}
            onAct={(action, reason) => act.mutate({ id: row.original.id, action, reason })}
          />
        </span>
      ),
    },
    {
      id: "by",
      header: t("colBy"),
      accessorFn: (r) => who(r.created_by),
      cell: ({ row }) => (
        <span className="flex min-w-0 flex-col gap-0.5 text-xs">
          <span className="text-ink">{who(row.original.created_by)}</span>
          <span className="break-words text-muted">{row.original.reason}</span>
          {row.original.reject_reason && <span className="break-words text-danger">{row.original.reject_reason}</span>}
          {row.original.withdraw_reason && (
            <span className="break-words text-muted">{t("withdrawnLine", row.original.withdraw_reason)}</span>
          )}
          {row.original.end_requested_by && row.original.end_reason && (
            <span className="break-words text-muted">{t("endLine", who(row.original.end_requested_by), row.original.end_reason)}</span>
          )}
        </span>
      ),
    },
    { id: "calendars", header: t("colCalendars"), accessorFn: (r) => r.calendars },
  ];
  return (
    <PageFrame
      title={t("eventsTitle")}
      description={t("eventsDescription")}
      actions={
        <div className="flex flex-wrap items-center gap-2">{proposals.actions}</div>
      }
    >
      <Section>
        {/* AA-1241 (S300 P2-08, D4): the events waiting for a second person, decided in the kit band. */}
        <ChangePendingBand
          className="mb-3"
          testId="event-pending"
          objectLabel={t("holidayLabel") as string}
          rows={rows}
          what={eventText}
          onAct={(id, action, reason) => act.mutateAsync({ id, action, reason }).catch(() => undefined)}
        />
        <DataTable<HolidayEvent>
          filters={
            <FilterBar
              selects={[
                {
                  key: "country",
                  label: t("filterCountry"),
                  allLabel: t("allCountries"),
                  options: (list.data?.countries ?? []).map((c) => ({ value: c.iso2, label: c.name })),
                  width: 190,
                },
                {
                  key: "state",
                  label: t("filterState"),
                  allLabel: t("allStates"),
                  options: [{ value: "waiting", label: t("stateWaiting") }],
                  width: 190,
                },
                {
                  key: "approvable",
                  label: t("filterShow"),
                  allLabel: t("allChanges"),
                  options: [{ value: "me", label: t("onlyMine") }],
                  width: 230,
                },
                {
                  key: "year",
                  label: t("filterYear"),
                  allLabel: t("allYears"),
                  options: yearChoices(thisYear).map((y) => ({ value: String(y), label: String(y) })),
                  width: 130,
                },
              ]}
            />
          }
          searchable={false}
          tableId="holiday-events"
          data={rows}
          columns={columns}
          getRowId={(r) => r.id}
          loading={list.isLoading}
          error={list.isError ? (list.error as Error).message : null}
          onRetry={() => list.refetch()}
          emptyTitle={t("eventsEmpty")}
          emptyDescription={t("eventsEmptyHint")}
          emptyAction={proposals.copy || undefined}
          tableMinWidth={880}
        />
      </Section>
      {proposals.drawers}
    </PageFrame>
  );
}

/** The page; its language is the staff shell's (AA-1128: the switch is in the top bar, ui/local/AdminShell.tsx). */
export function HolidayEventsView() {
  return <HolidayEvents />;
}
