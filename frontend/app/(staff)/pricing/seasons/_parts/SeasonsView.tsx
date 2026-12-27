"use client";
// app/(staff)/pricing/seasons/_parts/SeasonsView.tsx — Pricing → Seasons (AA-1091, bk-055, root ADR 0005b d4). Every
// season calendar (one per destination, the sell-side seasons a tour uses, or per supplier contract) with its ranges,
// what waits for approval and how many tours use it. A calendar opens in a drawer: the seasons of a year as the price
// code sees them (festive ranges from holiday events resolved, stop-sale shown apart), its ranges with their state, the
// season of the other dates, and a form to propose a range (fixed dates, or a festive range that follows a holiday
// event with days before and after). Every change waits for a second person and carries a reason (buttons from
// ui/booking/priceVersions.ts; the API decides: 403 maker_checker, 409 range_overlaps); people show by name. Own
// language switch (English default; messages.ts).
// AA-1241 (S300 UI audit P2-08, decision D4): a range and a new season of the other dates are proposed in the Booking
// ProposeFormDrawer (opened over the calendar drawer; its reason is the drawer's required reason field), the one
// maker-checker style of Pricing. "New calendar" stays a plain form: an empty calendar changes no price (a direct,
// audited write in the API).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import {
  SEASON_CODES,
  seasonsApi,
  type ChangeAction,
  type Person,
  type RangeBody,
  type SeasonCalendar,
  type SeasonCode,
  type SeasonRange,
  type SeasonCalendarList,
  type SeasonSync,
} from "@/lib/api/priceVersions";
import { suppliersApi } from "@/lib/api/suppliers";
import {
  Button,
  Checkbox,
  DataTable,
  DateField,
  Drawer,
  Field,
  FilterBar,
  FormDrawer,
  Input,
  KpiTile,
  PageFrame,
  PendingBand,
  ProposeFormDrawer,
  Pill,
  Section,
  Select,
  useCan,
  useStaff,
  useT,
  useToast,
  useUrlFilters,
  type ColumnDef,
  useChanged,
} from "@/ui";
import { CHANGE_TONE, SEASON_TONE, changeActions, personText } from "@/ui/booking/priceVersions";
import { REASON_MAX, changeItems } from "@/ui/booking/proposePricing";
import { S, type SeasonMessage } from "./messages";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useSelfApproval } from "@/lib/useSelfApproval";

function errorText(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

/** Who made or decided a change: the name, a label for the catalog sync or migrated data, the id as a fallback. */
export function useWho(): (p: Person | null | undefined) => string {
  const t = useT(S);
  return (p) =>
    personText(p, { migration: t("byMigration") as string, system: t("bySync") as string, seed: t("bySeed") as string, nobody: "—" });
}

function SeasonPill({ code }: { code: string }) {
  const t = useT(S);
  return <Pill tone={SEASON_TONE[code] ?? "neutral"}>{t(`season_${code}` as SeasonMessage) as string}</Pill>;
}

type ChangeItem = { state: SeasonRange["state"]; created_by: Person; end_requested_by: Person | null; kind?: string };

/** What the viewer may do on a range or holiday event in its state (the buttons the API would accept). */
export function useChangeActionsOf(): (item: ChangeItem) => ChangeAction[] {
  const me = useStaff().cis_user_id;
  const canWrite = useCan("season.write");
  const canApproveSeason = useCan("season.approve");
  // AA-1150: reviewing a stop-sale range (or its removal) is a stop-sale approval too (stop_sale.approve).
  const canApproveStop = useCan("stop_sale.approve");
  // AA-1158: the business owner approves her own season range or event (never a stop-sale: two people).
  const selfOk = useSelfApproval().approve;
  return (item) => {
    const stop = item.kind === "stop_sale";
    return changeActions(item, me, canWrite, canApproveSeason && (!stop || canApproveStop), selfOk && !stop);
  };
}

/** AA-1241 (S300 P2-08, D4): the ranges or holiday events waiting for a second person (a proposal, or a request to
 *  remove an approved one) in one kit PendingBand on top of their list: Approve, Reject and Withdraw behind the kit
 *  confirm, each with the reason the API needs (ADR 0005b d1: every action but an approval). */
export function ChangePendingBand<T extends ChangeItem & { id: string; note?: string; reason?: string; end_reason: string | null }>({
  rows,
  what,
  onAct,
  objectLabel,
  testId,
  className,
}: {
  rows: T[];
  what: (row: T) => string;
  onAct: (id: string, action: ChangeAction, reason?: string) => Promise<unknown>;
  objectLabel: string;
  testId: string;
  /** Spacing around the band (only drawn while a row waits). */
  className?: string;
}) {
  const t = useT(S);
  const me = useStaff().cis_user_id;
  const actionsOf = useChangeActionsOf();
  const items = changeItems(rows, what, actionsOf, (x) => t("endingItem", x) as string, me);
  if (!items.length) return null;
  const ending = new Set(rows.filter((r) => r.state === "ending").map((r) => r.id));
  return (
    <div className={className}>
      <PendingBand
        testId={testId}
        objectLabel={objectLabel}
        items={items}
        reasons={{ reject: { maxLength: REASON_MAX }, withdraw: { maxLength: REASON_MAX } }}
        onApprove={(i) => onAct(i.id, ending.has(i.id) ? "end_approve" : "approve")}
        onReject={(i, why) => onAct(i.id, ending.has(i.id) ? "end_reject" : "reject", why)}
        onWithdraw={(i, why) => onAct(i.id, "withdraw", why)}
      />
    </div>
  );
}

/** The button of an approved range or holiday event: propose to remove it (the ProposeFormDrawer, with its required
 *  reason); a second person approves the removal in the ChangePendingBand. A pending or ending row is decided there. */
export function ChangeButtons({
  item,
  onAct,
  busy,
  label,
  objectLabel,
}: {
  item: ChangeItem;
  onAct: (action: ChangeAction, reason?: string) => void;
  busy: boolean;
  /** What the row is, named in the drawer's object band ("Festive: 1 to 3 Feb"), and the kind of row. */
  label?: string;
  objectLabel?: string;
}) {
  const t = useT(S);
  const canEnd = useChangeActionsOf()(item).includes("end");
  const [asking, setAsking] = useState(false);
  if (!canEnd) return null;
  return (
    <span className="flex flex-wrap gap-1.5">
      <Button size="sm" variant="secondary" disabled={busy} onClick={() => setAsking(true)}>
        {t("act_end") as string}
      </Button>
      {asking && (
        <ProposeFormDrawer
          onClose={() => setAsking(false)}
          title={t("endTitle") as string}
          objectLabel={objectLabel}
          object={label}
          intro={t("endIntro") as string}
          reason={{ required: true, label: t("reasonLabel") as string, placeholder: t("reasonBody") as string, maxLength: REASON_MAX }}
          busy={busy}
          onSubmit={({ reason }) => {
            setAsking(false);
            onAct("end", reason);
          }}
        />
      )}
    </span>
  );
}

/** A range needs its two days, or the holiday event (country and code) it follows. */
function rangeIncomplete(followEvent: boolean, v: { country: string; event: string; first: string; last: string }): boolean {
  return followEvent ? !v.country || !v.event : !v.first || !v.last;
}

/** The drawer's error: the missing-dates sentence after a submit, else the API's answer. */
function rangeError(missing: boolean, err: unknown, t: ReturnType<typeof useT<typeof S.en>>): string | null {
  if (missing) return t("rangeMissing") as string;
  return err ? errorText(err, t("failed") as string) : null;
}

function RangeForm({ calendarId, calendarName, onDone }: { calendarId: string; calendarName: string; onDone: () => void }) {
  const t = useT(S);
  const toast = useToast();
  const qc = useQueryClient();
  const [kind, setKind] = useState<"season" | "stop_sale">("season");
  const [code, setCode] = useState<SeasonCode>("high");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [byEvent, setByEvent] = useState(false);
  const [country, setCountry] = useState("");
  const [event, setEvent] = useState("");
  const [before, setBefore] = useState("0");
  const [after, setAfter] = useState("0");
  const [missing, setMissing] = useState(false);
  const events = useQuery({ queryKey: ["holiday-events", "all"], queryFn: () => seasonsApi.events(), staleTime: 60_000 });
  const followEvent = kind === "season" && code === "festive" && byEvent;
  const propose = useMutation({
    mutationFn: (note: string) => {
      const body: RangeBody = followEvent
        ? {
            kind: "season",
            season_code: "festive",
            holiday_country: country,
            holiday_code: event,
            days_before: Number(before) || 0,
            days_after: Number(after) || 0,
            note: note.trim(),
          }
        : { kind, season_code: kind === "season" ? code : null, date_from: first, date_to: last, note: note.trim() };
      return seasonsApi.proposeRange(calendarId, body);
    },
    onSuccess: () => {
      toast.success(t("proposed"));
      qc.invalidateQueries({ queryKey: ["season-calendars"] });
      onDone();
    },
  });
  const changed = useChanged({ kind, code, first, last, byEvent, country, event, before, after });
  const incomplete = rangeIncomplete(followEvent, { country, event, first, last });
  const codes = [...new Set((events.data?.items ?? []).filter((e) => !country || e.country_iso2 === country).map((e) => e.code))];
  return (
    <ProposeFormDrawer
      onClose={onDone}
      title={t("proposeRange")}
      objectLabel={t("calendarLabel")}
      object={calendarName}
      reason={{ required: true, label: t("note"), placeholder: t("noteHint"), maxLength: REASON_MAX }}
      busy={propose.isPending}
      dirty={changed}
      error={rangeError(missing && incomplete, propose.error, t)}
      onSubmit={({ reason }) => {
        setMissing(incomplete);
        if (!incomplete) propose.mutate(reason);
      }}
    >
    <div className="flex flex-col gap-3" data-testid="range-form">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field label={t("kind")}>
          <Select value={kind} onChange={(e) => setKind(e.target.value as "season" | "stop_sale")}>
            <option value="season">{t("kind_season")}</option>
            <option value="stop_sale">{t("kind_stop_sale")}</option>
          </Select>
        </Field>
        {kind === "season" && (
          <Field label={t("season")}>
            <Select value={code} onChange={(e) => setCode(e.target.value as SeasonCode)}>
              {SEASON_CODES.map((c) => (
                <option key={c} value={c}>
                  {t(`season_${c}` as SeasonMessage) as string}
                </option>
              ))}
            </Select>
          </Field>
        )}
      </div>
      {kind === "season" && code === "festive" && (
        <label className="flex items-center gap-2 text-type-small text-body">
          <Checkbox checked={byEvent} onChange={(e) => setByEvent(e.target.checked)} />
          {t("useEvent")}
        </label>
      )}
      {followEvent ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label={t("eventCountry")}>
            <Select value={country} onChange={(e) => setCountry(e.target.value)}>
              <option value="">—</option>
              {(events.data?.countries ?? []).map((c) => (
                <option key={c.iso2} value={c.iso2}>
                  {c.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("eventCode")} hint={t("eventHint")}>
            <Input list="holiday-codes" value={event} onChange={(e) => setEvent(e.target.value.trim().toLowerCase())} />
            <datalist id="holiday-codes">
              {codes.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>
          </Field>
          <Field label={t("daysBefore")}>
            <Input inputMode="numeric" value={before} onChange={(e) => setBefore(e.target.value)} />
          </Field>
          <Field label={t("daysAfter")}>
            <Input inputMode="numeric" value={after} onChange={(e) => setAfter(e.target.value)} />
          </Field>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label={t("firstDay")}>
            <DateField value={first} onChange={setFirst} aria-label={t("firstDay")} />
          </Field>
          <Field label={t("lastDay")}>
            <DateField value={last} min={first || undefined} onChange={setLast} aria-label={t("lastDay")} />
          </Field>
        </div>
      )}
    </div>
    </ProposeFormDrawer>
  );
}

function CalendarDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const t = useT(S);
  const { formatDay } = useBookingFormat();
  const toast = useToast();
  const qc = useQueryClient();
  const me = useStaff().cis_user_id;
  const canWrite = useCan("season.write");
  const canApprove = useCan("season.approve");
  const [year, setYear] = useState(new Date().getFullYear());
  const [adding, setAdding] = useState(false);
  const [code, setCode] = useState<SeasonCode>("low");
  const [asking, setAsking] = useState<"propose" | null>(null);
  const [defaultReason, setDefaultReason] = useState<string | null>(null);
  const who = useWho();
  const q = useQuery({ queryKey: ["season-calendars", "one", id, year], queryFn: () => seasonsApi.calendar(id, year) });
  const refresh = () => qc.invalidateQueries({ queryKey: ["season-calendars"] });
  const act = useMutation({
    mutationFn: ({ rangeId, action, reason }: { rangeId: string; action: ChangeAction; reason?: string }) =>
      seasonsApi.decideRange(rangeId, action, reason),
    onSuccess: () => {
      toast.success(t("done"));
      refresh();
    },
    onError: (err) => toast.error(errorText(err, t("failed"))),
  });
  const def = useMutation({
    mutationFn: ({ what, reason }: { what: "propose" | "approve" | "reject"; reason?: string }) =>
      what === "propose" ? seasonsApi.proposeDefault(id, code, reason ?? "") : seasonsApi.decideDefault(id, what, reason),
    onSuccess: () => {
      toast.success(t("done"));
      setAsking(null);
      refresh();
    },
    onError: (err) => toast.error(errorText(err, t("failed"))),
  });
  const d = q.data;
  const thisYear = new Date().getFullYear();
  const rangeText = (r: SeasonRange) =>
    `${r.kind === "stop_sale" ? t("stopSale") : t(`season_${r.season_code ?? "low"}` as SeasonMessage)}: ${
      r.holiday_code
        ? t("eventRange", r.holiday_country ?? "", r.holiday_code, r.days_before, r.days_after)
        : t("fromTo", formatDay(r.date_from), formatDay(r.date_to))
    }`;
  return (
    <>
    <Drawer open onClose={onClose} title={d?.name ?? t("title")} width={720}>
      <div className="flex min-w-0 flex-col gap-4" data-testid="calendar-drawer">
        {q.isError && <p className="text-type-small text-danger">{errorText(q.error, t("failed"))}</p>}
        {d && (
          <>
            <section className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-type-small font-semibold text-ink">{t("seasonsOfYear", year)}</h3>
                <Select aria-label={t("year")} value={String(year)} onChange={(e) => setYear(Number(e.target.value))}>
                  {[thisYear - 1, thisYear, thisYear + 1, thisYear + 2].map((y) => (
                    <option key={y} value={y}>
                      {y}
                    </option>
                  ))}
                </Select>
              </div>
              <ul className="flex flex-col gap-1" data-testid="season-segments">
                {(d.segments ?? []).map((s) => (
                  <li key={s.from} className="flex flex-wrap items-center gap-2 text-type-small text-body">
                    <SeasonPill code={s.season} />
                    {t("fromTo", formatDay(s.from), formatDay(s.to))}
                  </li>
                ))}
                {(d.stop_sales ?? []).map((s) => (
                  <li key={`stop-${s.from}`} className="flex flex-wrap items-center gap-2 text-type-small text-body">
                    <Pill tone="danger">{t("stopSale")}</Pill>
                    {t("fromTo", formatDay(s.from), formatDay(s.to))}
                  </li>
                ))}
              </ul>
            </section>
            <section className="flex flex-col gap-2">
              <h3 className="text-type-small font-semibold text-ink">{t("defaultSeason")}</h3>
              <span className="flex flex-wrap items-center gap-2">
                <SeasonPill code={d.default_season} />
              </span>
              {d.pending_default_season ? (
                <PendingBand
                  testId="default-pending"
                  objectLabel={t("calendarLabel") as string}
                  items={[
                    {
                      id: "default",
                      title: t("defaultItem", t(`season_${d.pending_default_season}` as SeasonMessage) as string) as string,
                      by: d.default_requested_by ? who(d.default_requested_by) : null,
                      reason: d.default_request_reason,
                      mine: !!me && d.default_requested_by?.id === me,
                      canApprove: canApprove,
                    },
                  ]}
                  reasons={{ reject: { maxLength: REASON_MAX } }}
                  onApprove={() => def.mutateAsync({ what: "approve" }).catch(() => undefined)}
                  onReject={(_, reason) => def.mutateAsync({ what: "reject", reason }).catch(() => undefined)}
                />
              ) : (
                canWrite && (
                  <span className="flex flex-wrap items-center gap-2">
                    <Button size="sm" variant="secondary" disabled={def.isPending} onClick={() => {
                      setCode(d.default_season === "low" ? "high" : "low");
                      setAsking("propose");
                    }}>
                      {t("proposeDefault")}
                    </Button>
                  </span>
                )
              )}
            </section>
            <section className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-type-small font-semibold text-ink">{t("ranges")}</h3>
                {canWrite && !adding && (
                  <Button size="sm" variant="dashed" onClick={() => setAdding(true)}>
                    <Plus size={13} /> {t("proposeRange")}
                  </Button>
                )}
              </div>
              {!d.ranges.length && <p className="text-type-small text-muted">{t("noRanges")}</p>}
              <ChangePendingBand
                testId="range-pending"
                objectLabel={t("rangeLabel") as string}
                rows={d.ranges}
                what={rangeText}
                onAct={(rangeId, action, reason) => act.mutateAsync({ rangeId, action, reason }).catch(() => undefined)}
              />
              <ul className="flex flex-col gap-2">
                {d.ranges.map((r) => (
                  <li key={r.id} className="flex min-w-0 flex-col gap-1.5 rounded-md border border-line px-3 py-2.5" data-testid="season-range">
                    <span className="flex min-w-0 flex-wrap items-center gap-2 text-type-small">
                      {r.kind === "stop_sale" ? <Pill tone="danger">{t("stopSale")}</Pill> : <SeasonPill code={r.season_code ?? "low"} />}
                      <span className="min-w-0 break-words text-body">
                        {r.holiday_code
                          ? t("eventRange", r.holiday_country ?? "", r.holiday_code, r.days_before, r.days_after)
                          : t("fromTo", formatDay(r.date_from), formatDay(r.date_to))}
                      </span>
                      <Pill tone={CHANGE_TONE[r.state] ?? "neutral"}>{t(`state_${r.state}` as SeasonMessage) as string}</Pill>
                    </span>
                    <span className="break-words text-xs text-muted">
                      {t("byWho", who(r.created_by))} · {r.note}
                      {r.reject_reason ? ` · ${r.reject_reason}` : ""}
                      {r.withdraw_reason ? ` · ${t("withdrawnLine", r.withdraw_reason)}` : ""}
                    </span>
                    {r.end_requested_by && r.end_reason && (
                      <span className="break-words text-xs text-muted">{t("endLine", who(r.end_requested_by), r.end_reason)}</span>
                    )}
                    <ChangeButtons
                      item={r}
                      label={rangeText(r)}
                      objectLabel={t("rangeLabel") as string}
                      busy={act.isPending}
                      onAct={(action, reason) => act.mutate({ rangeId: r.id, action, reason })}
                    />
                  </li>
                ))}
              </ul>
            </section>
          </>
        )}
      </div>
    </Drawer>
    {adding && d && <RangeForm calendarId={id} calendarName={d.name} onDone={() => setAdding(false)} />}
    {asking === "propose" && d && (
      <ProposeFormDrawer
        onClose={() => setAsking(null)}
        title={t("defaultTitle")}
        objectLabel={t("calendarLabel")}
        object={d.name}
        intro={t("defaultIntro")}
        change={{
          before: { default_season: t(`season_${d.default_season}` as SeasonMessage) as string },
          after: { default_season: t(`season_${code}` as SeasonMessage) as string },
          fieldLabels: { default_season: t("defaultSeason") as string },
        }}
        reason={{ required: true, label: t("reasonLabel"), placeholder: t("reasonBody"), maxLength: REASON_MAX }}
        busy={def.isPending}
        dirty={code !== d.default_season}
        error={defaultReason}
        onSubmit={({ reason }) => {
          if (code === d.default_season) return setDefaultReason(t("defaultSame"));
          setDefaultReason(null);
          def.mutate({ what: "propose", reason });
        }}
      >
        <Field label={t("defaultSeason")} required>
          <Select value={code} onChange={(e) => setCode(e.target.value as SeasonCode)}>
            {SEASON_CODES.map((c) => (
              <option key={c} value={c}>
                {t(`season_${c}` as SeasonMessage) as string}
              </option>
            ))}
          </Select>
        </Field>
      </ProposeFormDrawer>
    )}
    </>
  );
}

function NewCalendarDrawer({ onClose, onMade }: { onClose: () => void; onMade: (id: string) => void }) {
  const t = useT(S);
  const toast = useToast();
  const qc = useQueryClient();
  const [kind, setKind] = useState<"destination" | "supplier_contract">("destination");
  const [search, setSearch] = useState("");
  const [destination, setDestination] = useState("");
  const [contract, setContract] = useState("");
  const [name, setName] = useState("");
  const places = useQuery({
    queryKey: ["catalog-places", search],
    queryFn: () => suppliersApi.places({ q: search || undefined, limit: 50 }),
    enabled: kind === "destination",
    staleTime: 60_000,
  });
  const create = useMutation({
    mutationFn: () =>
      seasonsApi.create({
        owner_kind: kind,
        destination_id: kind === "destination" ? destination : null,
        supplier_contract_id: kind === "supplier_contract" ? contract.trim() : null,
        name: name.trim(),
      }),
    onSuccess: (c) => {
      toast.success(t("created"));
      qc.invalidateQueries({ queryKey: ["season-calendars"] });
      onMade(c.id);
    },
  });
  const changed = useChanged({ kind, destination, contract, name });
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("newCalendar")}
      submitLabel={t("create")}
      busy={create.isPending}
      dirty={changed}
      error={create.error ? errorText(create.error, t("failed")) : null}
      onSubmit={() => create.mutate()}
    >
      <Field label={t("ownerKind")}>
        <Select value={kind} onChange={(e) => setKind(e.target.value as "destination" | "supplier_contract")}>
          <option value="destination">{t("owner_destination")}</option>
          <option value="supplier_contract">{t("owner_supplier_contract")}</option>
        </Select>
      </Field>
      {kind === "destination" ? (
        <>
          <Field label={t("pickDestination")}>
            <Input value={search} onChange={(e) => setSearch(e.target.value)} />
          </Field>
          <Field label={t("destination")}>
            <Select
              value={destination}
              onChange={(e) => {
                setDestination(e.target.value);
                const place = places.data?.items.find((p) => p.destination_id === e.target.value);
                if (place && !name) setName(place.name);
              }}
            >
              <option value="">—</option>
              {(places.data?.items ?? []).map((p) => (
                <option key={p.destination_id} value={p.destination_id}>
                  {p.name} · {p.country}
                </option>
              ))}
            </Select>
          </Field>
        </>
      ) : (
        <Field label={t("contractId")}>
          <Input value={contract} onChange={(e) => setContract(e.target.value)} />
        </Field>
      )}
      <Field label={t("name")} required>
        <Input maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
    </FormDrawer>
  );
}

/** AA-1128 B1: what the last catalog sync did with season calendars, so a run that assigns nothing is never silent. */
/** S291 (bk-075): tours left out of the last run because their last check is recent. */
function SyncDeferred({ count }: { count: number | undefined }) {
  const t = useT(S);
  if (!count) return null;
  return <span className="text-muted">{t("syncDeferred", count)}</span>;
}

function SyncPanel({ sync }: { sync: SeasonSync | null }) {
  const t = useT(S);
  const { formatDay } = useBookingFormat();
  if (!sync) return <p className="text-type-small text-muted">{t("syncNone")}</p>;
  const when = sync.finished_at ? formatDay(sync.finished_at.slice(0, 10)) : "—";
  return (
    <div
      role="status"
      className={`flex flex-col gap-1 rounded-lg border px-4 py-3 text-type-small text-body ${sync.degraded ? "border-warning bg-warning-soft" : "border-line bg-panel"}`}
    >
      <span className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-ink">{t("syncTitle")}</span>
        {sync.degraded && <Pill tone="warning">{t("syncDegradedPill") as string}</Pill>}
      </span>
      {sync.degraded && <span>{t("syncDegraded")}</span>}
      {sync.skipped ? (
        <span>{t("syncSkipped", sync.skipped)}</span>
      ) : (
        <>
          <span>{t("syncLine", when, sync.assigned, sync.picked)}</span>
          <span className="text-muted">{t("syncRest", sync.no_tour, sync.no_destination)}</span>
          {sync.timed_out > 0 && <span>{t("syncCut", sync.timed_out, sync.not_tried)}</span>}
          <SyncDeferred count={sync.deferred} />
        </>
      )}
      <span className="text-xs text-muted">{t("syncPolicy")}</span>
    </div>
  );
}

/** The tours still without a calendar and the last sync, once the API sends them (hidden before). */
function SyncSummary({ data }: { data: SeasonCalendarList | undefined }) {
  const t = useT(S);
  const without = data?.plans_without_calendar;
  if (without === undefined) return null;
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
      <KpiTile label={t("kpiWithout")} value={without} hintTone={without ? "warning" : "neutral"} />
      <div className="sm:col-span-2">
        <SyncPanel sync={data?.sync ?? null} />
      </div>
    </div>
  );
}

/** AA-1190: `?approvable=me` (the My work tile "Season changes to approve"): only the calendars with a waiting change
 *  the viewer may approve (each calendar's `approvable`, the tile's own count: never their own proposal or removal
 *  request, unless the business owner may approve her own; a stop-sale range only for a stop-sale reviewer). */
function useCalendars() {
  const list = useQuery({ queryKey: ["season-calendars", "all"], queryFn: () => seasonsApi.calendars() });
  const { get } = useUrlFilters();
  const mine = get("approvable") === "me";
  const all = list.data?.items ?? [];
  const items = mine ? all.filter((c) => (c.approvable ?? 0) > 0) : all;
  return { list, mine, items };
}

/** The "Waiting" KPI: every waiting change, or (`?approvable=me`) the ones the viewer may approve. */
function waitingKpi(items: SeasonCalendar[], mine: boolean): number {
  return mine
    ? items.reduce((n, c) => n + (c.approvable ?? 0), 0)
    : items.reduce((n, c) => n + c.waiting + (c.pending_default_season ? 1 : 0), 0);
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

function Seasons() {
  const t = useT(S);
  const canWrite = useCan("season.write");
  const [open, setOpen] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const { list, mine, items } = useCalendars();
  const approvableColumn: ColumnDef<SeasonCalendar, unknown> = {
    id: "approvable",
    header: t("colApprovable"),
    accessorFn: (r) => r.approvable ?? 0,
  };
  const columns: ColumnDef<SeasonCalendar, unknown>[] = [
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
  return (
    <PageFrame
      title={t("title")}
      description={t("description")}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          {canWrite && (
            <Button size="sm" variant="primary" onClick={() => setCreating(true)}>
              <Plus size={13} /> {t("newCalendar")}
            </Button>
          )}
        </div>
      }
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <KpiTile label={t("kpiCalendars")} value={list.data ? items.length : undefined} />
        <KpiTile
          label={t(mine ? "kpiMine" : "kpiWaiting")}
          value={list.data ? waitingKpi(items, mine) : undefined}
          hintTone="warning"
        />
        <KpiTile label={t("kpiPlans")} value={list.data ? items.reduce((n, c) => n + c.plans, 0) : undefined} />
      </div>
      <SyncSummary data={list.data} />
      <Section>
        <DataTable<SeasonCalendar>
          filters={<ApprovableFilter />}
          tableId="season-calendars"
          data={items}
          columns={columns}
          getRowId={(r) => r.id}
          loading={list.isLoading}
          error={list.isError ? (list.error as Error).message : null}
          onRetry={() => list.refetch()}
          onRowClick={(r) => setOpen(r.id)}
          emptyTitle={t("emptyTitle")}
          emptyDescription={t("emptyHint")}
          tableMinWidth={640}
        />
      </Section>
      {open && <CalendarDrawer id={open} onClose={() => setOpen(null)} />}
      {creating && (
        <NewCalendarDrawer
          onClose={() => setCreating(false)}
          onMade={(id) => {
            setCreating(false);
            setOpen(id);
          }}
        />
      )}
    </PageFrame>
  );
}

/** The page; its language is the staff shell's (AA-1128: the switch is in the top bar, ui/local/AdminShell.tsx). */
export function SeasonsView() {
  return <Seasons />;
}
