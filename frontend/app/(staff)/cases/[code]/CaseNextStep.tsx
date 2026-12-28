"use client";
// app/(staff)/cases/[code]/CaseNextStep.tsx — AA-1319: the one next step of a sold B2B trip in the case header (rules in
// ui/booking/caseNextStep.ts). The button only opens the place where the step is done (the Suppliers tab, or the
// on-request list of the B2B desk); it never writes. On that tab the sentence stands alone, so the tab keeps one primary
// button. A reader without the step's permission sees the sentence; without ops.read nothing is read or shown. While a
// read runs there is no step, and a failed read shows none (never "nothing waits").

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { caseCloseApi } from "@/lib/api/caseClose";
import type { TripCaseDetail } from "@/lib/api/types";
import { Button, Skeleton, useStaff } from "@/ui";
import { caseNextStep, nextStepReads, type NextStep, type StepKind } from "@/ui/booking/caseNextStep";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./CaseNextStep.messages";
import { useCaseReadiness } from "./useCaseReadiness";

type Key = keyof typeof MSG.en;
/** Per step: the sentence, and the words of its button ({0} = the count). */
const WORDS: Record<StepKind, { sentence: Key; button?: Key }> = {
  create: { sentence: "{0} sold items have no supplier booking yet.", button: "Create {0} supplier bookings" },
  request: { sentence: "{0} supplier bookings are still to request.", button: "Request {0} supplier bookings" },
  desk: { sentence: "An agency line waits for an answer on the B2B desk.", button: "Answer the agency line" },
  answers: { sentence: "{0} supplier bookings wait for the supplier's answer.", button: "Record {0} supplier answers" },
  blockers: { sentence: "{0} open items keep the trip from being ready.", button: "Resolve {0} open items" },
  reconfirm: { sentence: "{0} supplier bookings are to be reconfirmed before the start.", button: "Reconfirm {0} supplier bookings" },
  close: { sentence: "The trip is over and not closed yet.", button: "Check and close the trip" },
  none: { sentence: "Nothing waits on you now" },
};

function useNextStep(c: TripCaseDetail): { step: NextStep | null; loading: boolean } {
  const { permissions } = useStaff();
  const base = { channel: c.channel, status: c.status, can: (p: string) => permissions.includes(p) };
  const reads = nextStepReads(base);
  const { bookings, readiness } = useCaseReadiness(c.code, reads === "supply");
  const close = useQuery({ queryKey: ["case-close", c.code], queryFn: () => caseCloseApi.get(c.code), enabled: reads === "close" });
  const step = caseNextStep({
    ...base,
    supply: bookings.isError ? null : (bookings.data ?? null),
    readiness: readiness.isError ? null : (readiness.data ?? null),
    close: close.isError ? null : (close.data ?? null),
  });
  return { step, loading: bookings.isLoading || readiness.isLoading || close.isLoading };
}

export function CaseNextStep({ c, tab, onOpenSuppliers }: { c: TripCaseDetail; tab: string; onOpenSuppliers: () => void }) {
  const t = useT(MSG);
  const router = useRouter();
  const { step, loading } = useNextStep(c);
  if (loading) {
    return (
      <div role="status" aria-busy="true" aria-label={t("Loading the next step")} className="flex min-h-9 items-center">
        <Skeleton w={280} h={16} />
      </div>
    );
  }
  if (!step) return null;
  const { sentence, button } = WORDS[step.kind];
  const here = step.target === "suppliers" && tab === "suppliers";
  return (
    <div className="flex min-h-9 flex-wrap items-center gap-x-4 gap-y-2" data-testid="case-next-step" data-step={step.kind}>
      <p className="min-w-0 text-type-small text-body">
        <span className="font-semibold text-ink">{t("Next step")}:</span> {t(sentence, step.count)}
      </p>
      {button && step.allowed && !here && (
        <Button variant="primary" onClick={() => (step.target === "desk" ? router.push("/b2b-desk?tab=on-request") : onOpenSuppliers())}>
          {t(button, step.count)} <ArrowRight size={14} />
        </Button>
      )}
    </div>
  );
}
