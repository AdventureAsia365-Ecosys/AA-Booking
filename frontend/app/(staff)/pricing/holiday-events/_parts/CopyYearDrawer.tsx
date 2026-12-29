"use client";
// app/(staff)/pricing/holiday-events/_parts/CopyYearDrawer.tsx — AA-1320: "Copy last year" on Pricing → Holiday events.
// The events in use last year, one row each; the person confirms this year's days (or ticks "Same days as last year")
// and every included row goes out as an ordinary proposal (POST pricing/holiday-events, one after another), which a
// second person approves in the page's band. The rules (which rows, which days are filled in, what blocks a row) are
// in lib/holidayCopy.ts. Text in ../../seasons/_parts/messages.ts.

import { useId, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { seasonsApi } from "@/lib/api/priceVersions";
import {
  copyRows, leapDayMissing, rowProblem, setDay, setSameDays,
  type CopyDays, type CopyEdit, type CopyProblem, type CopyRow,
} from "@/lib/holidayCopy";
import { Button, Checkbox, DateField, EmptyState, ErrorState, Field, Input, Pill, ProposeFormDrawer, Select, Skeleton, useT, useToast } from "@/ui";
import { REASON_MAX } from "@/ui/booking/proposePricing";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { S } from "../../seasons/_parts/messages";

/** The API's answer for one row. "taken": 409 event_exists, somebody proposed it in the meantime. */
type Outcome = { kind: "sent" } | { kind: "taken" } | { kind: "refused"; text: string };

const rowName = (r: CopyRow) => `${r.was.name} (${r.country})`;
const names = (rows: CopyRow[]) => rows.map(rowName).join(", ");

/** The rows of the chosen year and country, with what was typed and what the API answered (both kept per row and year). */
function useCopyRows(target: number, country: string) {
  // Every event: the key and the call of the season range form (SeasonsView), under the page's invalidation.
  const events = useQuery({ queryKey: ["holiday-events", "all"], queryFn: () => seasonsApi.events() });
  const [edits, setEdits] = useState<Record<string, CopyEdit>>({});
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({});
  const rows = copyRows(events.data?.items ?? [], target, country).map((r) => ({ ...r, ...edits[r.key] }));
  const closed = (r: CopyRow) => r.taken || ["sent", "taken"].includes(outcomes[r.key]?.kind);
  return {
    events,
    rows,
    outcomes,
    closed,
    open: rows.filter((r) => !closed(r)),
    /** Something typed that was not sent, in any year or country chosen here. */
    dirty: Object.keys(edits).length > 0,
    edit: (key: string, change: CopyEdit) => setEdits((all) => ({ ...all, [key]: { ...all[key], ...change } })),
    settle(key: string, outcome: Outcome) {
      setOutcomes((all) => ({ ...all, [key]: outcome }));
      if (outcome.kind !== "refused") setEdits((all) => Object.fromEntries(Object.entries(all).filter(([k]) => k !== key)));
    },
  };
}

/** One proposal through the existing route. */
async function sendRow(row: CopyRow, reason: string): Promise<Outcome> {
  try {
    await seasonsApi.proposeEvent({
      country_iso2: row.country, code: row.code, name: row.name.trim(), date_from: row.first, date_to: row.last, reason,
    });
    return { kind: "sent" };
  } catch (err) {
    if (err instanceof ApiError && err.code === "event_exists") return { kind: "taken" };
    return { kind: "refused", text: err instanceof Error ? err.message : "" };
  }
}

function RowDay({ row, end, id, target, error, onEdit }: {
  row: CopyRow; end: keyof CopyDays; id: string; target: number; error?: string; onEdit: (change: CopyEdit) => void;
}) {
  const t = useT(S);
  const label = t(end === "first" ? "firstDay" : "lastDay");
  const range = end === "first" ? { min: `${target}-01-01`, max: `${target}-12-31` } : { min: row.first || undefined };
  return (
    <Field label={label} required error={leapDayMissing(row, end) ? t("copyLeapDay", target) : error}>
      <DateField id={id} value={row[end]} {...range} onChange={(day) => onEdit(setDay(row, end, day))} aria-label={label} />
    </Field>
  );
}

function RowFields({ row, target, idOf, problem, onEdit }: {
  row: CopyRow; target: number; idOf: (field: string) => string; problem: CopyProblem | null; onEdit: (change: CopyEdit) => void;
}) {
  const t = useT(S);
  const text = problem && (problem.kind === "wrongYear" ? t("copy_wrongYear", target) : t(`copy_${problem.kind}`));
  const errorOf = (field: CopyProblem["field"]) => (text && problem?.field === field ? text : undefined);
  return (
    <>
      <Field label={t("eventName")} required error={errorOf("name")}>
        <Input id={idOf("name")} maxLength={120} value={row.name} onChange={(e) => onEdit({ name: e.target.value })} />
      </Field>
      <Checkbox label={t("copySameDays")} checked={row.same} onChange={(e) => onEdit(setSameDays(row, e.target.checked))} />
      <div className="grid gap-3 sm:grid-cols-2">
        <RowDay row={row} end="first" id={idOf("first")} target={target} error={errorOf("first")} onEdit={onEdit} />
        <RowDay row={row} end="last" id={idOf("last")} target={target} error={errorOf("last")} onEdit={onEdit} />
      </div>
    </>
  );
}

type RowProps = {
  row: CopyRow; target: number; countryName: string; outcome?: Outcome; busy: boolean;
  /** After a send was tried: a day not filled in yet is an error, before that only a hint. */
  tried: boolean; idOf: (field: string) => string; onEdit: (change: CopyEdit) => void;
};

/** The country, the code (never changed) and last year's days. */
function RowFacts({ row, countryName, children }: { row: CopyRow; countryName: string; children?: ReactNode }) {
  const t = useT(S);
  const { formatDay } = useBookingFormat();
  return (
    <p className="m-0 break-words text-xs text-muted">
      {countryName} · {row.code} · {t("copyWas", t("fromTo", formatDay(row.was.first), formatDay(row.was.last)))}
      {children}
    </p>
  );
}

/** A row with nothing left to send: sent from here, or already in the target year. */
function ClosedRow({ row, target, countryName, outcome }: RowProps) {
  const t = useT(S);
  const sent = outcome?.kind === "sent";
  return (
    <>
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <span className="min-w-0 break-words font-medium text-ink">{row.was.name}</span>
        <Pill tone={sent ? "success" : "neutral"}>{sent ? t("copySent") : t("copyTaken", target)}</Pill>
      </div>
      <RowFacts row={row} countryName={countryName} />
    </>
  );
}

/** The problem to show now: a wrong day at once, a missing one only after a send was tried. */
function shownProblem(row: CopyRow, target: number, tried: boolean): CopyProblem | null {
  const problem = rowProblem(row, target);
  return tried || problem?.kind === "wrongYear" || problem?.kind === "wrongOrder" ? problem : null;
}

function OpenRow({ row, target, countryName, outcome, busy, tried, idOf, onEdit }: RowProps) {
  const t = useT(S);
  const unknown = !row.first || !row.last;
  return (
    <>
      <Checkbox label={row.was.name} checked={row.included} disabled={busy} onChange={(e) => onEdit({ included: e.target.checked })} />
      <RowFacts row={row} countryName={countryName}>
        {unknown && <span className="font-medium text-ink"> {t("copyCheck", target)}</span>}
      </RowFacts>
      {row.included && (
        <fieldset disabled={busy} className="m-0 flex min-w-0 flex-col gap-3 border-0 p-0">
          <RowFields row={row} target={target} idOf={idOf} problem={shownProblem(row, target, tried)} onEdit={onEdit} />
        </fieldset>
      )}
      {outcome?.kind === "refused" && <p className="m-0 break-words text-xs text-danger">{t("copyRefused", outcome.text || t("failed"))}</p>}
    </>
  );
}

/** The year to copy to and the country. The page opens on the year and country of what was sent, so both stay as they
 *  are after the first one (`fixed`). */
function YearAndCountry({ years, target, country, countries, fixed, busy, onChoose }: {
  years: number[]; target: number; country: string; countries: { iso2: string; name: string }[]; fixed: boolean; busy: boolean;
  onChoose: (year: number, country: string) => void;
}) {
  const t = useT(S);
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label={t("copyTo")} locked={fixed}>
        <Select value={String(target)} disabled={fixed || busy} onChange={(e) => onChoose(Number(e.target.value), country)}>
          {years.map((y) => <option key={y} value={y}>{y}</option>)}
        </Select>
      </Field>
      <Field label={t("country")} locked={fixed}>
        <Select value={country} disabled={fixed || busy} onChange={(e) => onChoose(target, e.target.value)}>
          <option value="">{t("allCountries")}</option>
          {countries.map((c) => <option key={c.iso2} value={c.iso2}>{c.name}</option>)}
        </Select>
      </Field>
    </div>
  );
}

/** The events while they load, when they do not, and when the year before has none in use. */
function RowsState({ events, empty, onPropose }: {
  events: ReturnType<typeof useCopyRows>["events"]; empty: string;
  /** Left out while days typed for another year or country are not sent: the other drawer would drop them. */
  onPropose?: () => void;
}) {
  const t = useT(S);
  if (events.data) return <EmptyState title={empty} action={onPropose && <Button size="sm" onClick={onPropose}>{t("newEvent")}</Button>} />;
  if (events.isError) return <ErrorState message={events.error.message} onRetry={() => events.refetch()} />;
  return <Skeleton h={96} />;
}

export function CopyYearDrawer({ initialCountry, onClose, onPropose, onSent }: {
  initialCountry: string;
  onClose: () => void;
  /** Open the drawer of one new event instead (nothing to copy). */
  onPropose: () => void;
  /** After a send with at least one new proposal: the page shows that year. */
  onSent: (year: number, countries: string[]) => void;
}) {
  const t = useT(S);
  const toast = useToast();
  const qc = useQueryClient();
  const base = useId();
  const thisYear = new Date().getFullYear();
  const [target, setTarget] = useState(thisYear + 1);
  const [country, setCountry] = useState(initialCountry);
  const [tried, setTried] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { events, rows, outcomes, closed, open, dirty, edit, settle } = useCopyRows(target, country);
  const chosen = open.filter((r) => r.included);
  const countries = events.data?.countries ?? [];
  const nameOf = (iso2: string) => countries.find((c) => c.iso2 === iso2)?.name ?? iso2;
  const idOf = (row: CopyRow, field: string) => `${base}-${row.key}-${field}`;
  const fixed = Object.values(outcomes).some((o) => o.kind === "sent");

  function choose(year: number, iso2: string) {
    setTarget(year);
    setCountry(iso2);
    setTried(false);
    setError(null);
  }

  const send = useMutation({
    mutationFn: async (reason: string) => {
      const done: { row: CopyRow; kind: Outcome["kind"] }[] = [];
      for (const row of chosen) {
        const outcome = await sendRow(row, reason);
        settle(row.key, outcome);
        done.push({ row, kind: outcome.kind });
      }
      return done;
    },
    onSuccess: (done) => {
      const of = (kind: Outcome["kind"]) => done.filter((d) => d.kind === kind).map((d) => d.row);
      const [sent, taken, refused] = [of("sent"), of("taken"), of("refused")];
      qc.invalidateQueries({ queryKey: ["holiday-events"] });
      if (sent.length) {
        toast.success([t("copySentToast", sent.length), taken.length ? t("copyTakenToast", names(taken), target) : ""].filter(Boolean).join(" "));
        onSent(target, sent.map((r) => r.country));
      }
      if (refused.length) setError(t("copyNotSent", names(refused)));
      else if (sent.length) onClose();
      else setError(t("copyTakenToast", names(taken), target)); // every row was already there: nothing went out
    },
  });

  /** Why nothing can be sent now, or null. */
  function blocked(): string | null {
    if (!events.data) return t("copyNotLoaded");
    if (!open.length) return t("copyNothingLeft", target);
    if (!chosen.length) return t("copyNoneChosen");
    const wrong = chosen.filter((r) => rowProblem(r, target));
    if (!wrong.length) return null;
    document.getElementById(idOf(wrong[0], rowProblem(wrong[0], target)!.field))?.focus();
    return t("copyIncomplete", names(wrong));
  }

  function submit(reason: string) {
    const why = blocked();
    setTried(true);
    setError(why);
    if (!why) send.mutate(reason);
  }

  return (
    <ProposeFormDrawer
      onClose={onClose}
      title={t("copyTitle")}
      intro={t("copyIntro")}
      width={640}
      reason={{ required: true, label: t("copyReason"), placeholder: t("reasonBody"), maxLength: REASON_MAX }}
      busy={send.isPending}
      dirty={dirty}
      error={error}
      onSubmit={({ reason }) => submit(reason)}
    >
      <YearAndCountry years={[thisYear, thisYear + 1, thisYear + 2]} target={target} country={country} countries={countries}
        fixed={fixed} busy={send.isPending} onChoose={choose} />
      {rows.length === 0 ? (
        <RowsState events={events} empty={t("copyEmpty", target - 1, country && nameOf(country))} onPropose={dirty ? undefined : onPropose} />
      ) : (
        <>
          <ul className="m-0 flex list-none flex-col gap-3 p-0">
            {rows.map((r) => {
              const Row = closed(r) ? ClosedRow : OpenRow;
              return (
                <li key={r.key} className="min-w-0">
                  <div role="group" aria-label={rowName(r)} className="flex min-w-0 flex-col gap-3 rounded-md border border-line p-3">
                    <Row row={r} target={target} countryName={nameOf(r.country)} outcome={outcomes[r.key]} busy={send.isPending}
                      tried={tried} idOf={(field) => idOf(r, field)} onEdit={(change) => { edit(r.key, change); setError(null); }} />
                  </div>
                </li>
              );
            })}
          </ul>
          <p className="m-0 text-sm text-ink" aria-live="polite" data-testid="copy-count">{t("copyCount", chosen.length)}</p>
        </>
      )}
    </ProposeFormDrawer>
  );
}
