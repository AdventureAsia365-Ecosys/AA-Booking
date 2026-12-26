"use client";
// app/(staff)/_parts/ReadinessStrip.tsx — a record's readiness at a glance (AA-1324, UI audit S300 P3-B08: "dải sẵn
// sàng"): a titled band of items, each a state icon, a label and a short value, under the record header so it is on
// the first screen of every tab. The rules live in lib/supplyReadiness.ts; this file only draws them. A state is told
// by its icon colour AND a word for screen readers (never by colour alone). An item with `href` links to where it is
// fixed (a tab of the same record).

import Link from "next/link";
import { CircleAlert, CircleCheck, Clock } from "lucide-react";
import type { ReadinessState } from "@/lib/supplyReadiness";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./ReadinessStrip.messages";

export interface StripItem {
  key: string;
  label: string;
  state: ReadinessState;
  value: React.ReactNode;
  href?: string;
}

const ICON = { ok: CircleCheck, warn: Clock, missing: CircleAlert } as const;
const COLOUR = { ok: "text-success", warn: "text-warning", missing: "text-danger" } as const;

export function ReadinessStrip({ title, items, testId = "readiness" }: { title: string; items: StripItem[]; testId?: string }) {
  const t = useT(MSG);
  const word = { ok: t("Ready"), warn: t("Needs a look"), missing: t("Missing") };
  return (
    <section aria-label={title} data-testid={testId} className="rounded-lg border border-line bg-card px-4 py-3">
      <h2 className="mb-2 text-type-caption font-semibold uppercase tracking-[0.06em] text-muted">{title}</h2>
      <ul className="grid grid-cols-2 gap-x-4 gap-y-3 sm:gap-x-6 xl:grid-cols-4">
        {items.map((i) => {
          const Icon = ICON[i.state];
          const body = (
            <>
              <Icon size={18} aria-hidden="true" className={`mt-0.5 shrink-0 ${COLOUR[i.state]}`} />
              <span className="flex min-w-0 flex-col">
                <span className="text-type-small font-semibold text-ink">
                  {i.label}
                  <span className="sr-only">: {word[i.state]}</span>
                </span>
                <span className="text-type-small text-body">{i.value}</span>
              </span>
            </>
          );
          return (
            <li key={i.key} data-readiness={i.key} data-state={i.state} className="min-w-0">
              {i.href ? (
                <Link href={i.href} className="flex min-w-0 items-start gap-2.5 rounded-md hover:bg-panel">
                  {body}
                </Link>
              ) : (
                <span className="flex min-w-0 items-start gap-2.5">{body}</span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
