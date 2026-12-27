"use client";
// app/(staff)/cases/_parts/StatusMultiSelect.tsx
// AA-683 (fe-cases) — the "Status (multi)" filter of spec §4.5. The value is a comma list in the URL key
// `status` (the API accepts `status=a,b`). A disclosure listbox (not a dialog): click outside or Escape closes.

import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { TRIP_CASE_STATUSES, type TripCaseStatus } from "@/lib/api/types";
import { Checkbox, ListButton, Pressable, STATUS_PHASES, TRIP_CASE_STATUS_META, controlStyle } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./StatusMultiSelect.messages";

export function parseStatuses(raw: string): TripCaseStatus[] {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter((s): s is TripCaseStatus => (TRIP_CASE_STATUSES as readonly string[]).includes(s));
}

export function StatusMultiSelect({ value, onChange }: { value: TripCaseStatus[]; onChange: (next: TripCaseStatus[]) => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const toggle = (s: TripCaseStatus) => onChange(value.includes(s) ? value.filter((v) => v !== s) : [...value, s]);
  const label =
    value.length === 0 ? t("All statuses") : value.length === 1 ? TRIP_CASE_STATUS_META[value[0]].label : t("{0} statuses", value.length);
  const groups = [...STATUS_PHASES, { key: "closed", label: t("Closed"), statuses: ["cancelled"] as TripCaseStatus[] }];

  return (
    // AA-996: the FilterBar shape (inline label before a 36 px control), so it shares the bar's single row.
    <div ref={ref} className="relative flex items-center gap-1.5" data-kit-filter="">
      <span className="shrink-0 whitespace-nowrap text-type-caption font-medium text-muted">{t("Status")}</span>
      {/* A select-like trigger: the kit control look on a bare surface (the kit focus ring stays: no `outline`). */}
      <Pressable
        display="inline"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        style={{ ...controlStyle("sm"), outline: undefined, minWidth: 140, justifyContent: "space-between", gap: 8 }}
      >
        <span className="truncate">{tx(label)}</span>
        <ChevronDown size={14} className="shrink-0 text-muted" />
      </Pressable>
      {open && (
        <div
          role="listbox"
          aria-multiselectable="true"
          aria-label={t("Statuses")}
          className="absolute left-0 top-full z-30 mt-1 max-h-[360px] w-[240px] overflow-y-auto rounded-lg border border-line bg-card p-2 shadow-lg"
        >
          {groups.map((g) => (
            <div key={g.key} className="mb-1 last:mb-0">
              <p className="px-2 pb-1 pt-1.5 text-type-caption font-semibold uppercase tracking-[0.08em] text-muted2">{tx(g.label)}</p>
              {g.statuses.map((s) => (
                <label
                  key={s}
                  role="option"
                  aria-selected={value.includes(s)}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-type-small text-body hover:bg-bg"
                >
                  <Checkbox checked={value.includes(s)} onChange={() => toggle(s)} />
                  {tx(TRIP_CASE_STATUS_META[s].label)}
                </label>
              ))}
            </div>
          ))}
          {value.length > 0 && (
            <ListButton density="compact" onClick={() => onChange([])} className="mt-1">
              {t("Clear status filter")}
            </ListButton>
          )}
        </div>
      )}
    </div>
  );
}
