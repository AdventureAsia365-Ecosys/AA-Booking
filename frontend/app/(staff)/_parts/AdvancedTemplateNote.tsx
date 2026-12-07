"use client";
// app/(staff)/_parts/AdvancedTemplateNote.tsx — AA-1382: the "Advanced" mark of the item-by-item Excel templates (the
// tour price workbook, the supplier pack, the rate sheet). Each of their drawers opens with it: a pilot FIT tour is
// priced with the DMC package prices (the package grid or the one-tour form on Price setup), not with these files. The
// files' own Read me sheets open with the same advice.

import Link from "next/link";
import { Pill } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./AdvancedTemplateNote.messages";

export function AdvancedTemplateNote({ showLink = true }: { showLink?: boolean }) {
  const t = useT(MSG);
  return (
    <div className="flex flex-col gap-1 rounded-md border border-line bg-bg px-3 py-2 text-xs text-body" data-testid="advanced-template-note">
      <span className="flex flex-wrap items-center gap-2">
        <Pill tone="warning" dot={false}>
          {t("Advanced")}
        </Pill>
        <span className="min-w-0 break-words">
          {t("Pilot FIT: use DMC package prices on Price setup (one row per tour, the DMC's net per person). This file is for hotels, services and prices entered item by item.")}
        </span>
      </span>
      {showLink && (
        <Link className="self-start font-semibold text-accent-deep hover:underline" href="/pricing/workbench">
          {t("Open Price setup")}
        </Link>
      )}
    </div>
  );
}
