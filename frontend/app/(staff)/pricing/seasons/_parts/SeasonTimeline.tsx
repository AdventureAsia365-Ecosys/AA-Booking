"use client";
// app/(staff)/pricing/seasons/_parts/SeasonTimeline.tsx — AA-1320: one year of every season calendar on one bar each,
// above the list of Pricing > Seasons (GET /booking/pricing/season-timeline: the calendars that say something, seasons
// already decided by the API). By country, then supplier contracts, then places without a known country. The bar is only
// a picture (hidden from screen readers): the same ranges stand under it in words, with the holiday event behind a
// festive one, so nothing depends on colour or on hover. A holiday event a calendar follows that has no approved dates
// in the year is named with a link to where they are entered. The name opens the calendar's drawer.
// The query key starts with "season-calendars": every change on this page and an approved holiday event renew it too.

import { useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { SEASON_CODES, seasonsApi, type SeasonTimelineItem } from "@/lib/api/priceVersions";
import { barOf, groupRows, joinSpans, monthStarts, yearOf, type DaySpan, type TimelineGroup } from "@/lib/seasonTimeline";
import { EmptyState, ErrorState, KitLink, LinkButton, Section, Select, TONE, TableSkeleton, UI_LOCALE, useBookingFormat, useT } from "@/ui";
import { SEASON_TONE } from "@/ui/booking/priceVersions";
import { useThisYear, yearChoices } from "@/ui/booking/useThisYear";
import { S, type SeasonMessage } from "./messages";

const solid = (season: string): CSSProperties => ({ background: TONE[SEASON_TONE[season] ?? "neutral"].solid });

/** Its place on the bar. A single day stays wide enough to see, on 31 December too. */
function place(year: number, span: DaySpan): CSSProperties {
  const { left, width } = barOf(year, span);
  return { left: `min(${left}%, 100% - var(--spacing))`, width: `max(${width}%, var(--spacing))` };
}

function useSeasonName(): (code: string) => string {
  const t = useT(S);
  return (code) => t(`season_${code}` as SeasonMessage) as string;
}

function Legend() {
  const t = useT(S);
  const seasonName = useSeasonName();
  return (
    <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0 text-type-caption text-muted" data-testid="timeline-legend">
      {SEASON_CODES.map((code) => (
        <li key={code} className="flex items-center gap-1.5">
          <span
            aria-hidden
            className={`h-3 w-5 rounded-sm ${code === "low" ? "border border-line bg-neutral-bg" : ""}`}
            style={code === "low" ? undefined : solid(code)}
          />
          {seasonName(code)}
        </li>
      ))}
      <li className="flex items-center gap-1.5">
        <span aria-hidden className="h-1 w-5 bg-ink" />
        {t("tlStopLegend")}
      </li>
    </ul>
  );
}

/** The twelve months over the bars of a group: initials on a phone. */
function Months({ year }: { year: number }) {
  const { lang } = useBookingFormat();
  const name = (month: number, style: "short" | "narrow") =>
    new Intl.DateTimeFormat(UI_LOCALE[lang], { month: style, timeZone: "UTC" }).format(Date.UTC(year, month - 1, 1));
  return (
    <div aria-hidden className="relative h-4 text-type-caption text-muted">
      {monthStarts(year).map(({ month, left }) => (
        <span key={month} className="absolute top-0" style={{ left: `${left}%` }}>
          <span className="lg:hidden">{name(month, "narrow")}</span>
          <span className="hidden lg:inline">{name(month, "short")}</span>
        </span>
      ))}
    </div>
  );
}

function Bar({ year, item, stops }: { year: number; item: SeasonTimelineItem; stops: DaySpan[] }) {
  return (
    <div aria-hidden className="flex flex-col gap-0.5" data-testid="timeline-bar">
      <div className="relative h-4 overflow-hidden rounded-sm border border-line bg-neutral-bg">
        {monthStarts(year).slice(1).map(({ month, left }) => (
          <span key={month} className="absolute inset-y-0 border-l border-line" style={{ left: `${left}%` }} />
        ))}
        {yearOf(item).ranges.map((r) => (
          <span key={r.from} className="absolute inset-y-0" style={{ ...place(year, r), ...solid(r.season) }} />
        ))}
      </div>
      {stops.length > 0 && (
        <div className="relative h-1 overflow-hidden">
          {stops.map((s) => (
            <span key={s.from} className="absolute inset-y-0 bg-ink" style={place(year, s)} />
          ))}
        </div>
      )}
    </div>
  );
}

/** The bar in words. */
function Words({ item, stops }: { item: SeasonTimelineItem; stops: DaySpan[] }) {
  const t = useT(S);
  const { formatDay } = useBookingFormat();
  const seasonName = useSeasonName();
  const { ranges, low } = yearOf(item);
  const days = (s: DaySpan) => (s.from === s.to ? formatDay(s.from) : (t("fromTo", formatDay(s.from), formatDay(s.to)) as string));
  return (
    <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-0.5 p-0 text-type-small text-body">
      {ranges.map((r) => (
        <li key={r.from}>
          <span className="font-semibold text-ink">{seasonName(r.season)}</span>
          {r.events.length > 0 && ` (${r.events.join(", ")})`}: {days(r)}
        </li>
      ))}
      {low !== "none" && <li className="text-muted">{t(low === "all" ? "tlLowAll" : "tlLowRest")}</li>}
      {stops.map((s) => (
        <li key={`stop-${s.from}`}>
          <span className="font-semibold text-ink">{t("stopSale")}</span>: {days(s)}
        </li>
      ))}
    </ul>
  );
}

/** The holiday events the calendar follows that have no approved dates in the year: no festive price then. */
function MissingEvents({ year, item }: { year: number; item: SeasonTimelineItem }) {
  const t = useT(S);
  if (!item.missing_events.length) return null;
  return (
    <p className="m-0 flex flex-wrap items-center gap-x-3 text-type-small text-warning" data-testid="timeline-missing">
      {t("tlMissing", year)}
      {item.missing_events.map(({ country, code }) => (
        <KitLink
          key={`${country}-${code}`}
          look="inline"
          className="inline-flex min-h-11 items-center"
          href={`/pricing/holiday-events?country=${encodeURIComponent(country)}&year=${year}`}
        >
          {country} {code}
        </KitLink>
      ))}
    </p>
  );
}

function Row({ year, item, onOpen }: { year: number; item: SeasonTimelineItem; onOpen: (id: string) => void }) {
  const stops = joinSpans(item.stop_sales);
  return (
    <li className="grid min-w-0 grid-cols-1 gap-x-4 border-t border-line py-2 lg:grid-cols-4" data-testid="timeline-row">
      <LinkButton className="min-h-11 min-w-0 self-start break-words" onClick={() => onOpen(item.calendar_id)}>
        {item.name}
      </LinkButton>
      <div className="flex min-w-0 flex-col justify-center gap-1.5 lg:col-span-3">
        <Bar year={year} item={item} stops={stops} />
        <Words item={item} stops={stops} />
        <MissingEvents year={year} item={item} />
      </div>
    </li>
  );
}

function groupTitle(group: TimelineGroup<SeasonTimelineItem>, t: ReturnType<typeof useT<typeof S.en>>): string {
  if (group.kind === "country") return group.country;
  return t(group.kind === "contract" ? "tlContracts" : "tlUnknown") as string;
}

function Groups({ year, items, onOpen }: { year: number; items: SeasonTimelineItem[]; onOpen: (id: string) => void }) {
  const t = useT(S);
  return (
    <div className="flex flex-col gap-5">
      <Legend />
      {groupRows(items).map((group) => (
        <div key={`${group.kind}-${group.country}`} data-testid="timeline-group">
          <div className="grid grid-cols-1 gap-x-4 gap-y-1 pb-1 lg:grid-cols-4">
            <h3 className="m-0 text-type-small font-semibold text-ink">{groupTitle(group, t)}</h3>
            <div className="min-w-0 lg:col-span-3">
              <Months year={year} />
            </div>
          </div>
          <ul className="m-0 list-none p-0">
            {group.rows.map((item) => (
              <Row key={item.calendar_id} year={year} item={item} onOpen={onOpen} />
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** The calendars of one year: waiting, failed, none, or the bars. */
function TimelineYear({ year, onOpen }: { year: number; onOpen: (calendarId: string) => void }) {
  const t = useT(S);
  const q = useQuery({ queryKey: ["season-calendars", "timeline", year], queryFn: () => seasonsApi.timeline(year) });
  if (q.isPending) return <TableSkeleton cols={2} />;
  if (q.isError) return <ErrorState message={q.error.message || (t("failed") as string)} onRetry={() => q.refetch()} />;
  if (!q.data.items.length) return <EmptyState title={t("tlEmptyTitle") as string} description={t("tlEmptyHint") as string} />;
  return <Groups year={year} items={q.data.items} onOpen={onOpen} />;
}

export function SeasonTimeline({ onOpen }: { onOpen: (calendarId: string) => void }) {
  const t = useT(S);
  const thisYear = useThisYear();
  const [picked, setPicked] = useState<number | null>(null);
  const year = picked ?? thisYear;
  return (
    <Section
      testId="season-timeline"
      title={t("tlTitle")}
      description={t("tlHint")}
      actions={
        <Select className="min-h-11" aria-label={t("tlYear") as string} value={String(year ?? "")} onChange={(e) => setPicked(Number(e.target.value))}>
          {yearChoices(thisYear).map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </Select>
      }
    >
      {year === null ? <TableSkeleton cols={2} /> : <TimelineYear year={year} onOpen={onOpen} />}
    </Section>
  );
}
