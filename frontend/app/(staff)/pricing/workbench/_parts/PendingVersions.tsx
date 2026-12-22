"use client";
// app/(staff)/pricing/workbench/_parts/PendingVersions.tsx — AA-1190: the pending price versions on top of Price setup,
// oldest first; a row opens that tour's Versions tab, where the diff is approved. Two views by URL:
//   ?pending_versions=me    the versions the viewer may approve (the My work tile "Price versions to approve" and the
//                           business owner's "Only you decide" band: the same count)
//   ?pending_versions=all   AA-1394: every pending version, the viewer's own included (the links of the preview of the
//                           business owner's Today)
// A row names the tour by its title, never by its key. "Review sheet" (AA-1400) approves the clean ones in one action.

import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { priceVersionsApi, type PriceVersion } from "@/lib/api/priceVersions";
import { Button, DateText, Pressable, Section, useCan, useT, useUrlFilters } from "@/ui";
import { SimulatedPill } from "@/ui/booking/SimulatedPill";
import { tourName } from "@/ui/booking/priceWorkbench";
import { ReviewSheet } from "./ReviewSheet";
import { M } from "./messages";
import { R } from "./reviewSheet.messages";

type Scope = "me" | "all";
type Open = (tourKey: string) => void;
type TitleOf = (tourKey: string) => string | null;

export function PendingVersions({ onOpen, titleOf }: { onOpen: Open; titleOf: TitleOf }) {
  const { get, set } = useUrlFilters();
  const scope = get("pending_versions");
  if (scope !== "me" && scope !== "all") return null;
  return <PendingVersionsList key={scope} scope={scope} titleOf={titleOf} onOpen={onOpen} onClose={() => set("pending_versions", null)} />;
}

/** The title with its count ("…" while loading) and the line under it. */
function useHeading(scope: Scope, count: number | undefined): { title: ReactNode; description: ReactNode } {
  const t = useT(M);
  if (scope === "all") return { title: t("pendingAllTitle", count ?? "…"), description: t("pendingAllDescription") };
  return { title: count === undefined ? t("pendingTitleLoading") : t("pendingTitle", count), description: t("pendingDescription") };
}

function PendingVersionsList({ scope, titleOf, onOpen, onClose }: { scope: Scope; titleOf: TitleOf; onOpen: Open; onClose: () => void }) {
  const t = useT(M);
  const tr = useT(R);
  const q = useQuery({
    queryKey: ["price-versions", "pending", scope],
    queryFn: () => priceVersionsApi.pending(scope === "me" ? "me" : undefined),
  });
  const canApprove = useCan("price_version.approve"); // AA-1400: the review sheet (approve clean ones in one action)
  const [sheet, setSheet] = useState(false);
  const { title, description } = useHeading(scope, q.data?.items.length);
  return (
    <Section
      testId="pending-versions"
      title={title}
      description={description}
      actions={
        <span className="flex flex-wrap gap-2">
          {canApprove && <Button size="sm" variant="secondary" onClick={() => setSheet(true)} testId="review-sheet-open">{tr("open")}</Button>}
          <Button size="sm" variant="ghost" onClick={onClose} testId="pending-versions-close">
            {t("pendingClose")}
          </Button>
        </span>
      }
      padded={false}
    >
      <PendingRows scope={scope} items={q.data?.items} error={q.error} titleOf={titleOf} onOpen={onOpen} />
      {sheet && <ReviewSheet onClose={() => setSheet(false)} onOpen={(key) => { setSheet(false); onOpen(key); }} />}
    </Section>
  );
}

function PendingRows({ scope, items, error, titleOf, onOpen }: { scope: Scope; items: PriceVersion[] | undefined; error: Error | null; titleOf: TitleOf; onOpen: Open }) {
  const t = useT(M);
  if (error) return <p className="px-5 py-4 text-type-small text-danger">{error.message}</p>;
  if (!items) return <p className="px-5 py-4 text-type-small text-muted">{t("pendingLoading")}</p>;
  if (items.length === 0) return <p className="px-5 py-4 text-type-small text-muted">{t(scope === "all" ? "pendingAllEmpty" : "pendingEmpty")}</p>;
  return (
    <ul>
      {items.map((v) => (
        <PendingRow key={v.id} v={v} title={titleOf(v.source_id)} onOpen={onOpen} />
      ))}
    </ul>
  );
}

function PendingRow({ v, title, onOpen }: { v: PriceVersion; title: string | null; onOpen: Open }) {
  const t = useT(M);
  return (
    <li className="border-b border-line2 last:border-b-0">
      <Pressable onClick={() => onOpen(v.source_id)} testId={`pending-version-${v.id}`}>
        <span className="flex w-full flex-wrap items-center justify-between gap-2 px-5 py-3 text-left hover:bg-bg">
          <span className="flex min-w-0 flex-col gap-0.5">
            <span className="break-words text-type-small font-semibold text-ink">
              {tourName({ title, tour_key: v.source_id }, t("unnamedTour"))} · v{v.version_no} · {v.label}{" "}
              <SimulatedPill label={v.simulated_label} />
            </span>
            <span className="text-xs text-muted">{t("pendingBy", v.created_by?.name ?? v.created_by?.id ?? "")}</span>
          </span>
          {v.submitted_at ? <DateText value={v.submitted_at} relative className="text-xs text-muted" /> : null}
        </span>
      </Pressable>
    </li>
  );
}
