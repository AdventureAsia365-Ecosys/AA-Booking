"use client";
// app/(staff)/_parts/WorkqueueSwitch.tsx — AA-1389 (root ADR 0025 6.7, T17): Settings > General, administrators only
// (capability workqueue.approve). The switch and the two limits of GET /booking/workqueue/v1/counts, the route the CIS
// and CRM Today pages read Booking's counts from. One action turns it off at once (no second approver); every change
// writes an audit row (backend app/workqueue_settings.py, bk-093 settings row).
// AA-1390 (bk-113): the other direction too, the relay behind Booking Today: its switch and four limits. A save of one
// side sends that side only (the API keeps a relay value that was left out); the serve values are always required.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { bkGet, bkSend } from "@/lib/api/client";
import { Button, DateText, ErrorState, Field, Input, SkeletonBar, Switch, useToast } from "@/ui";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import { useT } from "@/ui/core/useI18n";
import { TODAY_PEERS_KEY } from "@/ui/booking/useTodayPeers";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./WorkqueueSwitch.messages";

type ServeLimit = "serve_per_minute" | "serve_per_client_per_minute";
type RelayLimit = "relay_fresh_s" | "relay_stale_max_s" | "relay_timeout_ms" | "relay_max_parallel";
type Limit = ServeLimit | RelayLimit;
type Serve = { serve_enabled: boolean } & Record<ServeLimit, number>;
type Relay = { relay_enabled: boolean } & Record<RelayLimit, number>;
type Details = Serve &
  Relay & { configured: boolean; updated_at: string | null; bounds: Record<Limit, [number, number]> };
type Change = Serve & Partial<Relay>;

const SERVE_LIMITS: readonly ServeLimit[] = ["serve_per_minute", "serve_per_client_per_minute"];
const RELAY_LIMITS: readonly RelayLimit[] = ["relay_fresh_s", "relay_stale_max_s", "relay_timeout_ms", "relay_max_parallel"];

const serveOf = (d: Details): Serve => ({
  serve_enabled: d.serve_enabled,
  serve_per_minute: d.serve_per_minute,
  serve_per_client_per_minute: d.serve_per_client_per_minute,
});

const KEY = ["workqueue-settings"];
const PATH = "workqueue-settings";

export function WorkqueueSwitch() {
  const tr = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: () => bkGet<Details>(PATH), retry: retryUnlessClientError });
  const save = useMutation({
    mutationFn: (values: Change) => bkSend<Details>(PATH, { method: "PUT", body: values }),
    onSuccess: (data) => {
      qc.setQueryData(KEY, data);
      void qc.invalidateQueries({ queryKey: TODAY_PEERS_KEY }); // Today and the Apps menu follow the switch at once
      toast.success(tr("Cross-app counts saved"));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const d = q.data;
  return (
    <section className="grid gap-4 lg:grid-cols-[300px_minmax(0,1fr)] lg:gap-8">
      <div>
        <h2 className="text-type-h3 font-semibold text-ink">{tr("Cross-app counts")}</h2>
        <p className="mt-1 text-type-small text-muted">
          {tr("Whether Booking tells the CIS and CRM Today pages how many items wait for a person here, and whether Booking Today asks CIS the same. Counts only: never names, money, ids or text. Turning it off applies at once; every change is in the audit log.")}
        </p>
      </div>
      <div className="min-w-0 rounded-lg border border-line bg-card p-5 sm:p-6">
        {q.isLoading ? (
          <SkeletonBar h={120} r={8} />
        ) : q.isError || !d ? (
          <ErrorState message={tx((q.error as Error | null)?.message ?? "")} onRetry={() => q.refetch()} />
        ) : !d.configured ? (
          <p className="text-type-small text-muted">{tr("Not set up yet: the database change for this setting is not applied.")}</p>
        ) : (
          <div className="flex flex-col gap-4">
            <SwitchRow
              label={tr("Answer the CIS and CRM Today")}
              note={tr("Off: the other apps show Booking as unavailable, never as zero. Outside Dev it stays off until the audience-bound sign-in is live.")}
              checked={d.serve_enabled}
              disabled={save.isPending}
              onChange={(next) => save.mutate({ ...serveOf(d), serve_enabled: next })}
            />
            <Limits
              key={SERVE_LIMITS.map((k) => d[k]).join("-")}
              names={SERVE_LIMITS}
              d={d}
              pending={save.isPending}
              onSave={(v) => save.mutate({ ...serveOf(d), ...v })}
              testId="workqueue-serve-save"
            />
            <SwitchRow
              label={tr("Show CIS items on Booking Today")}
              note={tr("Off: Booking Today and the Apps menu leave CIS out. Outside Dev it stays off until the audience-bound sign-in is live.")}
              checked={d.relay_enabled}
              disabled={save.isPending}
              onChange={(next) => save.mutate({ ...serveOf(d), relay_enabled: next })}
            />
            <Limits
              key={RELAY_LIMITS.map((k) => d[k]).join("-")}
              names={RELAY_LIMITS}
              d={d}
              pending={save.isPending}
              onSave={(v) => save.mutate({ ...serveOf(d), ...v })}
              testId="workqueue-relay-save"
            />
            <span className="text-xs text-muted">
              {tr("Last changed")}: {d.updated_at ? <DateText value={d.updated_at} withTime /> : "—"}
            </span>
          </div>
        )}
      </div>
    </section>
  );
}

function SwitchRow({ label, note, checked, disabled, onChange }: {
  label: string; note: string; checked: boolean; disabled: boolean; onChange: (next: boolean) => void;
}) {
  return (
    <div className="flex items-center gap-3 rounded-md bg-panel px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="text-type-small font-medium text-ink">{label}</p>
        <p className="mt-0.5 text-xs text-muted">{note}</p>
      </div>
      <Switch label={label} checked={checked} disabled={disabled} onChange={onChange} />
    </div>
  );
}

/** The limits of one side, a form of its own: its fields start from the saved values (keyed on them, no effect to sync). */
function Limits<K extends Limit>({ names, d, pending, onSave, testId }: {
  names: readonly K[]; d: Details; pending: boolean; onSave: (v: Record<K, number>) => void; testId: string;
}) {
  const tr = useT(MSG);
  const [text, setText] = useState(() => Object.fromEntries(names.map((k) => [k, String(d[k])])) as Record<K, string>);
  const words: Record<Limit, { label: string; hint: (low: number, high: number) => string }> = {
    serve_per_minute: { label: tr("Requests per person and minute"), hint: (a, b) => tr("Allowed {0} to {1}, per API task.", a, b) },
    serve_per_client_per_minute: { label: tr("Requests per calling app and minute"), hint: (a, b) => tr("Allowed {0} to {1}, per API task.", a, b) },
    relay_fresh_s: { label: tr("Keep an answer (seconds)"), hint: (a, b) => tr("Allowed {0} to {1}. CIS is not asked again for the same person in this time.", a, b) },
    relay_stale_max_s: { label: tr("Show the last counts after a failure (seconds)"), hint: (a, b) => tr("Allowed {0} to {1}. Older counts are not shown; the page says CIS did not answer.", a, b) },
    relay_timeout_ms: { label: tr("Wait for an answer (milliseconds)"), hint: (a, b) => tr("Allowed {0} to {1}.", a, b) },
    relay_max_parallel: { label: tr("Calls to one app at the same time"), hint: (a, b) => tr("Allowed {0} to {1}, per API task.", a, b) },
  };
  // An emptied field is no zero (0 is allowed for some limits): it cannot be saved. The API judges the bounds.
  const complete = names.every((k) => /^\d+$/.test(text[k].trim()));
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        {names.map((k) => (
          <Field key={k} label={words[k].label} hint={words[k].hint(d.bounds[k][0], d.bounds[k][1])}>
            <Input type="number" inputMode="numeric" value={text[k]} onChange={(e) => setText((old) => ({ ...old, [k]: e.target.value }))} />
          </Field>
        ))}
      </div>
      <div className="flex justify-end">
        <Button
          variant="secondary"
          disabled={pending || !complete}
          testId={testId}
          onClick={() => onSave(Object.fromEntries(names.map((k) => [k, Number(text[k])])) as Record<K, number>)}
        >
          {tr("Save limits")}
        </Button>
      </div>
    </>
  );
}
