"use client";
// app/(staff)/_parts/WorkqueueSwitch.tsx — AA-1389 (root ADR 0025 6.7, T17): Settings > General, administrators only
// (capability workqueue.approve). The switch and the two limits of GET /booking/workqueue/v1/counts, the route the CIS
// and CRM Today pages read Booking's counts from. One action turns it off at once (no second approver); every change
// writes an audit row (backend app/workqueue_settings.py, bk-092 settings row).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { bkGet, bkSend } from "@/lib/api/client";
import { Button, DateText, ErrorState, Field, Input, SkeletonBar, Switch, useToast } from "@/ui";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./WorkqueueSwitch.messages";

type Values = { serve_enabled: boolean; serve_per_minute: number; serve_per_client_per_minute: number };
type Details = Values & {
  configured: boolean;
  updated_at: string | null;
  bounds: { serve_per_minute: [number, number]; serve_per_client_per_minute: [number, number] };
};

const KEY = ["workqueue-settings"];
const PATH = "workqueue-settings";

export function WorkqueueSwitch() {
  const tr = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: () => bkGet<Details>(PATH), retry: retryUnlessClientError });
  const save = useMutation({
    mutationFn: (values: Values) => bkSend<Details>(PATH, { method: "PUT", body: values }),
    onSuccess: (data) => {
      qc.setQueryData(KEY, data);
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
          {tr("Whether Booking tells the CIS and CRM Today pages how many items wait for a person here. Counts only: never names, money, ids or text. Turning it off applies at once; every change is in the audit log.")}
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
            <div className="flex items-center gap-3 rounded-md bg-panel px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="text-type-small font-medium text-ink">{tr("Answer the CIS and CRM Today")}</p>
                <p className="mt-0.5 text-xs text-muted">
                  {tr("Off: the other apps show Booking as unavailable, never as zero. Outside Dev it stays off until the audience-bound sign-in is live.")}
                </p>
              </div>
              <Switch
                label={tr("Answer the CIS and CRM Today")}
                checked={d.serve_enabled}
                disabled={save.isPending}
                onChange={(next) =>
                  save.mutate({
                    serve_enabled: next,
                    serve_per_minute: d.serve_per_minute,
                    serve_per_client_per_minute: d.serve_per_client_per_minute,
                  })
                }
              />
            </div>
            <Limits key={`${d.serve_per_minute}-${d.serve_per_client_per_minute}`} d={d} pending={save.isPending} onSave={(v) => save.mutate(v)} />
          </div>
        )}
      </div>
    </section>
  );
}

/** The two limits, a form of its own: its fields start from the saved values (keyed on them, no effect to sync). */
function Limits({ d, pending, onSave }: { d: Details; pending: boolean; onSave: (v: Values) => void }) {
  const tr = useT(MSG);
  const [person, setPerson] = useState(String(d.serve_per_minute));
  const [client, setClient] = useState(String(d.serve_per_client_per_minute));
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label={tr("Requests per person and minute")}
          hint={tr("Allowed {0} to {1}, per API task.", d.bounds.serve_per_minute[0], d.bounds.serve_per_minute[1])}
        >
          <Input type="number" inputMode="numeric" value={person} onChange={(e) => setPerson(e.target.value)} />
        </Field>
        <Field
          label={tr("Requests per calling app and minute")}
          hint={tr("Allowed {0} to {1}, per API task.", d.bounds.serve_per_client_per_minute[0], d.bounds.serve_per_client_per_minute[1])}
        >
          <Input type="number" inputMode="numeric" value={client} onChange={(e) => setClient(e.target.value)} />
        </Field>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-xs text-muted">
          {tr("Last changed")}: {d.updated_at ? <DateText value={d.updated_at} withTime /> : "—"}
        </span>
        <Button
          variant="secondary"
          disabled={pending}
          onClick={() =>
            onSave({ serve_enabled: d.serve_enabled, serve_per_minute: Number(person), serve_per_client_per_minute: Number(client) })
          }
        >
          {tr("Save limits")}
        </Button>
      </div>
    </>
  );
}
