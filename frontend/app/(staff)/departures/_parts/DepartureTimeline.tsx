"use client";
// app/(staff)/departures/_parts/DepartureTimeline.tsx — the departure board's capacity timeline (AA-1323, S300 UI audit
// §3.2 "Departures": the month calendar of divs had no grid role, chips without a date and 35 cells for 4 departures).
// One row per trip plan, one column per day of the month; a departure sits on its start day as a block filled by its
// seats sold of the capacity ("sold/capacity"), outlined by its state (guaranteed, at risk, cancelled, open incident).
// Desktop and tablet: an ARIA grid (row headers = trip plans, column headers = days) with one tab stop and the arrow
// keys, Home and End moving between departures (ui/booking/departureBoard.ts gridMove); wide months scroll sideways
// inside the section. Phone (< 640 px): the plans as a list, each departure a chip that names its date.

import { useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { BoardDeparture } from "@/lib/api/departureBoard";
import { Pressable } from "@/ui";
import { gridMove, monthDays, occupancy, timelineRows } from "@/ui/booking/departureBoard";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useT } from "@/ui/core/useI18n";
import { DepartureStatus, SeatsBar } from "./shared";
import { MSG } from "./DepartureTimeline.messages";

const WEEKDAY_SHORT = ["S", "M", "T", "W", "T", "F", "S"]; // getUTCDay order, Sunday first

/** The words a screen reader and the tooltip give a departure: date, plan, seats and state. */
function useDepartureName() {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  return (d: BoardDeparture, title: string) => {
    const state =
      d.status === "cancelled" ? t("cancelled") : d.status === "guaranteed" ? t("guaranteed") : d.at_risk ? t("at risk") : t("scheduled");
    const extra = d.open_incident ? t(", open incident") : "";
    return t("{0}, {1}: {2} sold, {3} held, {4} free of {5}, {6}{7}", formatDay(d.start_date), title, d.sold, d.held, d.free, d.capacity, state, extra);
  };
}

function tone(d: BoardDeparture): string {
  if (d.status === "cancelled") return "border-line2 bg-card text-muted2 line-through";
  if (d.open_incident) return "border-danger bg-card text-ink";
  if (d.at_risk) return "border-warning bg-card text-ink";
  if (d.status === "guaranteed") return "border-success bg-card text-ink";
  return "border-line bg-card text-ink";
}

export function DepartureTimeline({
  month,
  items,
  loading,
  onOpen,
}: {
  month: string;
  items: BoardDeparture[];
  loading: boolean;
  onOpen: (id: string) => void;
}) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const name = useDepartureName();
  const planTitle = (row: { title: string | null; source_id: string }) => row.title ?? t("Tour {0}", row.source_id.slice(0, 8));
  const days = useMemo(() => monthDays(month), [month]);
  const rows = useMemo(() => timelineRows(items), [items]);
  // Reading order of the focusable departures and their [row, column] (the grid's roving tab stop).
  const order = useMemo(() => {
    const out: { id: string; cell: [number, number] }[] = [];
    rows.forEach((row, r) => days.forEach((day, c) => (row.byDay[day] ?? []).forEach((d) => out.push({ id: d.id, cell: [r, c] }))));
    return out;
  }, [rows, days]);
  const [active, setActive] = useState<string | null>(null);
  const stop = order.some((o) => o.id === active) ? active : (order[0]?.id ?? null);
  const refs = useRef(new Map<string, HTMLButtonElement | null>());

  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    const from = order.findIndex((o) => o.id === stop);
    if (from < 0) return;
    const to = gridMove(
      order.map((o) => o.cell),
      from,
      e.key,
    );
    if (to === null) return;
    e.preventDefault();
    const id = order[to].id;
    setActive(id);
    refs.current.get(id)?.focus();
  }

  const template = `minmax(150px, 200px) repeat(${days.length}, minmax(26px, 1fr))`;
  return (
    <>
      {/* Phone: the plans as a list, each departure a chip with its date. */}
      <ul className="flex flex-col gap-4 sm:hidden" data-testid="board-plan-list" aria-busy={loading}>
        {loading ? (
          <li className="text-type-small text-muted">{t("Loading…")}</li>
        ) : rows.length === 0 ? (
          <li className="text-type-small text-muted2">{t("No departure this month.")}</li>
        ) : (
          rows.map((row) => (
            <li key={row.source_id} className="flex flex-col gap-2">
              <span className="text-type-small font-semibold text-ink">
                {planTitle(row)}
                {row.country && <span className="font-normal text-muted"> · {row.country}</span>}
              </span>
              {days.flatMap((day) =>
                (row.byDay[day] ?? []).map((d) => (
                  <Pressable key={d.id} onClick={() => onOpen(d.id)} title={name(d, planTitle(row))} testId="board-chip" className="min-w-0">
                    <span className={`flex w-full min-w-0 flex-col gap-1 rounded-md border px-2 py-1.5 text-left ${tone(d)}`}>
                      <span className="text-xs font-medium">{formatDay(d.start_date)}</span>
                      <SeatsBar d={d} />
                      {(d.at_risk || d.open_incident || d.status !== "scheduled") && <DepartureStatus d={d} />}
                    </span>
                  </Pressable>
                )),
              )}
            </li>
          ))
        )}
      </ul>
      <div className="hidden sm:block" data-testid="board-timeline" aria-busy={loading}>
        {loading && <p className="pb-2 text-type-small text-muted">{t("Loading the departures of this month…")}</p>}
        {!loading && rows.length === 0 ? (
          <p className="text-type-small text-muted2">{t("No departure this month with these filters.")}</p>
        ) : (
          <div className="overflow-x-auto pb-1">
            <div
              role="grid"
              aria-label={t("Departures by trip plan and day")}
              aria-rowcount={rows.length + 1}
              aria-colcount={days.length + 1}
              onKeyDown={onKey}
              className="flex min-w-[960px] flex-col"
              data-testid="board-grid"
            >
              <div role="row" aria-rowindex={1} className="grid border-b border-line2" style={{ gridTemplateColumns: template }}>
                <span role="columnheader" aria-colindex={1} className="px-2 pb-1.5 text-type-caption font-semibold uppercase tracking-[0.04em] text-muted">
                  {t("Trip plan")}
                </span>
                {days.map((day, c) => {
                  const wd = new Date(`${day}T00:00:00Z`).getUTCDay();
                  return (
                    <span
                      key={day}
                      role="columnheader"
                      aria-colindex={c + 2}
                      aria-label={formatDay(day)}
                      className={`flex flex-col items-center pb-1.5 text-type-caption leading-tight ${wd === 0 || wd === 6 ? "text-muted2" : "text-muted"}`}
                    >
                      <span aria-hidden="true">{WEEKDAY_SHORT[wd]}</span>
                      <span aria-hidden="true" className="bk-tabular font-semibold">
                        {Number(day.slice(8))}
                      </span>
                    </span>
                  );
                })}
              </div>
              {rows.map((row, r) => (
                <div
                  key={row.source_id}
                  role="row"
                  aria-rowindex={r + 2}
                  className="grid min-h-[48px] items-stretch border-b border-line2 last:border-b-0"
                  style={{ gridTemplateColumns: template }}
                >
                  <span role="rowheader" aria-colindex={1} className="flex min-w-0 flex-col justify-center px-2 py-1.5">
                    <span className="truncate text-type-small font-medium text-ink" title={planTitle(row)}>
                      {planTitle(row)}
                    </span>
                    <span className="truncate text-type-caption text-muted">
                      {row.country ? `${row.country} · ` : ""}
                      {row.count === 1 ? t("1 departure") : t("{0} departures", row.count)}
                    </span>
                  </span>
                  {days.map((day, c) => (
                    <span key={day} role="gridcell" aria-colindex={c + 2} className="flex min-w-0 flex-col justify-center gap-0.5 px-0.5 py-1">
                      {(row.byDay[day] ?? []).map((d) => {
                        const fill = d.capacity > 0 ? Math.min(100, (d.sold / d.capacity) * 100) : (occupancy(d) ?? 0);
                        return (
                          <Pressable
                            key={d.id}
                            ref={(el) => {
                              refs.current.set(d.id, el);
                            }}
                            tabIndex={d.id === stop ? 0 : -1}
                            title={name(d, planTitle(row))}
                            testId="board-block"
                            onFocus={() => setActive(d.id)}
                            onClick={() => onOpen(d.id)}
                            className="min-w-0"
                          >
                            <span
                              className={`relative flex h-10 w-full min-w-0 flex-col items-center justify-end overflow-hidden rounded-md border text-type-caption leading-none hover:border-accent-border ${tone(d)}`}
                            >
                              <span aria-hidden="true" className="absolute inset-x-0 bottom-0 bg-accent-soft" style={{ height: `${fill}%` }} />
                              {/* The name is the full sentence (date, plan, seats, state); the short "sold/capacity" is
                                  visual only, so the visible text never contradicts the name (axe label-content). */}
                              <span className="sr-only">{name(d, planTitle(row))}</span>
                              {/* sold over capacity, stacked so two-digit counts fit a day column */}
                              <span aria-hidden="true" className="bk-tabular relative flex flex-col items-center pb-1">
                                <span className="font-semibold">{d.sold}</span>
                                <span className="border-t border-current px-0.5 text-muted">{d.capacity}</span>
                              </span>
                            </span>
                          </Pressable>
                        );
                      })}
                    </span>
                  ))}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </>
  );
}
