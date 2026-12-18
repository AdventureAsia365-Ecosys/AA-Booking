"use client";
// app/(staff)/pricing/workbench/_parts/EndingVersions.tsx — AA-1446: the published price versions that end within the
// reminder days of Pricing > Policy (price_version_reminder_days) and that no later version of the tour follows,
// soonest first, on top of Price setup. Shown by URL (?ending_versions=all: the My work tile "Price versions ending" on
// Today opens it); a row opens that tour's Versions tab at the version, where "Repeat for next year" makes the next
// draft. A row names the tour by its title, never by its key alone.

import { useQuery } from "@tanstack/react-query";
import { priceVersionsApi, type EndingVersion } from "@/lib/api/priceVersions";
import { Button, Pressable, Section, useT, useUrlFilters } from "@/ui";
import { tourName } from "@/ui/booking/priceWorkbench";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { M } from "./messages";

type Open = (tourKey: string, versionId: string) => void;

export function EndingVersions({ onOpen }: { onOpen: Open }) {
  const { get, set } = useUrlFilters();
  if (get("ending_versions") !== "all") return null;
  return <EndingList onOpen={onOpen} onClose={() => set("ending_versions", null)} />;
}

function EndingList({ onOpen, onClose }: { onOpen: Open; onClose: () => void }) {
  const t = useT(M);
  const q = useQuery({ queryKey: ["price-versions", "ending"], queryFn: () => priceVersionsApi.ending() });
  const items = q.data?.items;
  return (
    <Section
      testId="ending-versions"
      title={t("endingTitle", items?.length ?? "…")}
      description={t("endingDescription")}
      actions={
        <Button size="sm" variant="ghost" onClick={onClose} testId="ending-versions-close">
          {t("pendingClose")}
        </Button>
      }
      padded={false}
    >
      {q.error ? (
        <p className="px-5 py-4 text-type-small text-danger">{(q.error as Error).message}</p>
      ) : !items ? (
        <p className="px-5 py-4 text-type-small text-muted">{t("pendingLoading")}</p>
      ) : items.length === 0 ? (
        <p className="px-5 py-4 text-type-small text-muted">{t("endingEmpty")}</p>
      ) : (
        <ul>
          {items.map((v) => (
            <EndingRow key={v.id} v={v} onOpen={onOpen} />
          ))}
        </ul>
      )}
    </Section>
  );
}

function EndingRow({ v, onOpen }: { v: EndingVersion; onOpen: Open }) {
  const t = useT(M);
  const { formatDay } = useBookingFormat();
  return (
    <li className="border-b border-line2 last:border-b-0">
      <Pressable onClick={() => onOpen(v.source_id, v.id)} testId={`ending-version-${v.id}`}>
        <span className="flex w-full flex-wrap items-center justify-between gap-2 px-5 py-3 text-left hover:bg-bg">
          <span className="flex min-w-0 flex-col gap-0.5">
            <span className="break-words text-type-small font-semibold text-ink">
              {tourName({ title: v.title, tour_key: v.source_id }, t("unnamedTour"))} · v{v.version_no} · {v.label}
            </span>
            <span className="text-xs text-muted">{t("endingLine", formatDay(v.last_day), v.days_left)}</span>
          </span>
        </span>
      </Pressable>
    </li>
  );
}
