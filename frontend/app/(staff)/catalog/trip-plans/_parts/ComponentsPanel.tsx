"use client";
// app/(staff)/catalog/trip-plans/_parts/ComponentsPanel.tsx — AA-1091: the trip plan's Components tab. Lists the
// plan's bookable hotels and services (GET …/components; what an agency quote prices) and opens the components drawer
// of Price setup ("Suggest from the itinerary": matches from the CIS days, accept / change / reject, then Save).

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Sparkles } from "lucide-react";
import { priceWorkbenchApi } from "@/lib/api/priceWorkbench";
import { Button, Pill, Section, useCan } from "@/ui";
import { ComponentsDrawer } from "../../../pricing/workbench/_parts/ComponentsDrawer";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./ComponentsPanel.messages";

export function ComponentsPanel({ sourceId, title }: { sourceId: string; title: string | null }) {
  const t = useT(MSG);
  const tx = useTx();
  const canEdit = useCan("trip_plan.write");
  const [open, setOpen] = useState(false);
  const list = useQuery({ queryKey: ["plan-components", sourceId], queryFn: () => priceWorkbenchApi.components(sourceId) });
  const items = list.data?.items ?? [];
  return (
    <Section
      title={t("Hotels & services")}
      actions={
        <Button variant={canEdit ? "primary" : "secondary"} size="sm" onClick={() => setOpen(true)}>
          <Sparkles size={13} /> {canEdit ? t("Suggest from the itinerary") : t("See suggestions")}
        </Button>
      }
    >
      <div className="flex min-w-0 flex-col gap-2" data-testid="plan-components">
        <p className="text-type-small text-muted">
          {t("The hotels and services an agency quote prices, day by day. Each needs a published supplier rate for the tour to price;")}
          <Link href="/pricing/workbench" className="font-semibold text-accent-deep hover:underline">
            {t("Price setup")}
          </Link>{" "}
          {t("shows what every tour still needs.")}
        </p>
        {list.isLoading && <p className="text-type-small text-muted">{t("Loading…")}</p>}
        {list.isError && (
          <p className="text-type-small text-body" role="alert">
            {tx((list.error as Error).message)}
          </p>
        )}
        {!list.isLoading && !items.length && <p className="text-type-small text-muted2">{t("No hotels or services yet.")}</p>}
        <ul className="flex flex-col gap-1.5">
          {items.map((c) => (
            <li key={`${c.day_no}-${c.component_id}`} className="flex min-w-0 flex-wrap items-center gap-2 text-type-small">
              <span className="w-14 shrink-0 text-muted">{t("Day")} {c.day_no}</span>
              <span className="min-w-0 break-words text-body">{tx(c.label)}</span>
              {!c.active && <Pill tone="danger">{t("Inactive")}</Pill>}
            </li>
          ))}
        </ul>
      </div>
      {open && <ComponentsDrawer sourceId={sourceId} title={tx(title)} onClose={() => setOpen(false)} />}
    </Section>
  );
}
