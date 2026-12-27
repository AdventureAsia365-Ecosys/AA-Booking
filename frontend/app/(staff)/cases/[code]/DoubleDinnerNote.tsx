"use client";
// app/(staff)/cases/[code]/DoubleDinnerNote.tsx — AA-1369: the double-dinner warnings of an agency (B2B) booking's
// lines as quoted (GET /booking/b2b-desk/bookings/{code}/confirmation, staff-only `line_warnings`): a hotel night on
// half board, full board or all inclusive whose day also holds a priced meal service. A warning only: the price is
// as quoted. Shown in the case's Agency booking section; nothing when no line has one.

import { useQuery } from "@tanstack/react-query";
import { bkGet } from "@/lib/api/client";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { warningRows, type LineWarning } from "@/ui/booking/doubleDinner";
import { MSG } from "./DoubleDinnerNote.messages";

interface Confirmation {
  line_warnings?: Record<string, LineWarning[]>;
}

export function DoubleDinnerNote({ code }: { code: string }) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const doc = useQuery({
    queryKey: ["agency-booking", code, "line-warnings"],
    queryFn: () => bkGet<Confirmation>(`b2b-desk/bookings/${encodeURIComponent(code)}/confirmation`, { format: "json" }),
    retry: false,
  });
  const rows = warningRows(doc.data?.line_warnings);
  if (!rows.length) return null;
  return (
    <div className="mb-4 rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-type-small text-body" role="status" data-testid="double-dinner">
      <p className="font-semibold text-ink">{t("Possible double dinner")}</p>
      <ul className="mt-1 flex flex-col gap-0.5">
        {rows.map(([ref, w]) => (
          <li key={`${ref}-${w.date}`}>{t("Line {0}, {1}: the hotel night is on {2} and a dinner or meal service is also priced that day.", ref, formatDay(w.date), w.meal_plan)}</li>
        ))}
      </ul>
      <p className="mt-1 text-xs text-muted">{t("The price is as quoted. Check with the supplier which dinner the travellers get.")}</p>
    </div>
  );
}
