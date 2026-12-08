"use client";
// app/(staff)/today/_parts/PriceSetupCard.tsx
// AA-1190 / AA-1318 — the price setup progress card of the Today page, for the price setup makers (price_version.write
// with pricing.read): the trip plans per next step of the price workbench (GET /booking/my-work/price-setup, the
// workbench's own summary), each step opening the workbench filtered on it.
// AA-1318 (S300 UI audit J-03): one vocabulary with the price setup page. "Sellable" = the plans that are done (the
// workbench KPI "Sellable"); "Ready to make sellable" = the step where only the switch is left. The headline says
// "of N served (M not served)", so the served total and the workbench's "Trip plans" (every plan) are never two
// unexplained numbers. The page reads the card's data (it waits for it before drawing what is below the list).

import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";
import type { PriceSetupProgress } from "@/lib/api/myWork";
import { PRICE_SETUP_STEPS, workbenchStepHref } from "@/lib/myWork";
import { ErrorState, KpiTile, Section } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./TodayInbox.messages";

/** The served plans: the API's served_total, else total minus the not-served step (an older API). */
export function servedOf(d: PriceSetupProgress): { served: number; notServed: number } {
  const notServed = d.by_next_step.not_served ?? 0;
  return { served: d.served_total ?? d.total - notServed, notServed };
}

export function PriceSetupCard({ q }: { q: UseQueryResult<PriceSetupProgress, unknown> }) {
  const tr = useT(MSG);
  const tx = useTx();
  const d = q.data;
  const steps = d ? PRICE_SETUP_STEPS.filter((s) => (d.by_next_step[s.step] ?? 0) > 0) : [];
  const counts = d ? servedOf(d) : null;
  return (
    <Section
      testId="today-price-setup"
      title={tr("Price setup progress")}
      description={tr("Tours by their next price setup step. Each number opens the price setup with that step.")}
      actions={
        <Link href="/pricing/workbench" className="text-xs font-semibold text-accent-deep hover:underline">
          {tr("Open the price setup")}
        </Link>
      }
    >
      {q.isError ? (
        <ErrorState message={tr("The price setup could not load. {0}", (q.error as Error).message)} onRetry={() => q.refetch()} />
      ) : d && counts ? (
        <div className="flex flex-col gap-3">
          <p className="text-sm font-semibold text-ink" data-testid="today-price-setup-sellable">
            {tr("{0} sellable of {1} served tours", d.by_next_step.done ?? 0, counts.served)}{" "}
            {counts.notServed > 0 ? (
              <span className="font-normal text-muted" data-testid="today-price-setup-not-served">
                {tr("({0} not served)", counts.notServed)}
              </span>
            ) : null}
          </p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-4 lg:grid-cols-4">
            {steps.map((s) => (
              <Link
                key={s.step}
                href={workbenchStepHref(s.step)}
                aria-label={tx(s.label)}
                data-testid={`today-price-setup-${s.step}`}
                className="block min-w-0 rounded-lg outline-none [&>div]:h-full transition hover:-translate-y-px hover:shadow-kit-md focus-visible:ring-2 focus-visible:ring-accent-border"
              >
                <KpiTile size="sm" label={tx(s.label)} value={d.by_next_step[s.step] ?? 0} />
              </Link>
            ))}
          </div>
          {d.degraded ? (
            <p className="text-xs text-muted">{tr("Some tour titles could not be read from the catalog; the counts are complete.")}</p>
          ) : null}
        </div>
      ) : null}
    </Section>
  );
}
