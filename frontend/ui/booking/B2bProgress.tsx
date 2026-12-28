"use client";
// ui/booking/B2bProgress.tsx — AA-1319: the progress of a sold B2B trip case (b2bSteps.ts): Agency confirmed, Suppliers
// confirmed (booked of to book), Ready to travel, On trip, Completed. The shared Stepper (Inquiry, Proposal, …) stays for
// B2C history, for a B2B case in another status and for the cancelled banner. On a phone the steps are five bars and the
// step the trip stands on is named under them, with a supplier step that opened again.

import { Check } from "lucide-react";
import { useT } from "@/ui/core/useI18n";
import type { B2bStep, B2bStepKey, B2bStepState } from "./b2bSteps";
import { MSG } from "./B2bProgress.messages";

const LABEL: Record<B2bStepKey, keyof typeof MSG.en> = {
  agency: "Agency confirmed",
  suppliers: "Suppliers confirmed",
  ready: "Ready to travel",
  on_trip: "On trip",
  completed: "Completed",
};
const BAR: Record<B2bStepState, string> = { done: "bg-accent", current: "bg-accent-border", open: "bg-warning", future: "bg-line" };
const TEXT: Record<B2bStepState, string> = {
  done: "text-body",
  current: "font-semibold text-ink",
  open: "font-semibold text-ink",
  future: "text-muted2",
};

function useStepText() {
  const t = useT(MSG);
  return (s: B2bStep) => `${t(LABEL[s.key])}${s.count ? ` (${s.count.booked}/${s.count.total})` : ""}`;
}

function Step({ s }: { s: B2bStep }) {
  const t = useT(MSG);
  const text = useStepText();
  return (
    <li className="min-w-0" aria-current={s.state === "current" ? "step" : undefined} data-step={s.key} data-state={s.state}>
      <div className={`h-1 rounded-full ${BAR[s.state]}`} />
      <p className={`sr-only items-center gap-1.5 text-xs md:not-sr-only md:mt-2 md:flex ${TEXT[s.state]}`}>
        {s.state === "done" && <Check size={12} strokeWidth={3} className="shrink-0 text-accent-deep" aria-hidden />}
        <span className="min-w-0 break-words">{text(s)}</span>
        {s.state === "done" && <span className="sr-only">: {t("done")}</span>}
        {s.state === "open" && <span className="shrink-0">· {t("open again")}</span>}
      </p>
    </li>
  );
}

export function B2bProgress({ steps }: { steps: B2bStep[] }) {
  const t = useT(MSG);
  const text = useStepText();
  const named = steps.filter((s) => s.state === "current" || s.state === "open");
  return (
    <div data-testid="b2b-progress">
      <ol aria-label={t("Trip case progress")} className="grid grid-cols-5 gap-2 md:gap-4">
        {steps.map((s) => (
          <Step key={s.key} s={s} />
        ))}
      </ol>
      {/* Phone: the labels do not fit five columns; screen readers have them in the list above. */}
      <p className="mt-2 text-xs font-semibold text-ink md:hidden" aria-hidden>
        {(named.length ? named : steps.slice(-1)).map((s) => (s.state === "open" ? `${text(s)} · ${t("open again")}` : text(s))).join(" · ")}
      </p>
    </div>
  );
}
