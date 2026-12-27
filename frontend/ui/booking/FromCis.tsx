// ui/booking/FromCis.tsx
// AA-683 — CIS-owned content is read-only in Booking (ADR 0004 O7, UI spec §7): a "From CIS" chip on
// every such block (AA-1391: the kit chip, a neutral label), and an "Edit in CIS" link for the roles that edit
// content there (admin, content_creator).

import { ExternalLink } from "lucide-react";
import { CIS_ADMIN_URL, CIS_CONSOLE_PATH } from "@/lib/config";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./FromCis.messages";
import { Pill } from "./StatusBadge";

export function FromCisTag() {
  const t = useT(MSG);
  return (
    <Pill tone="neutral" dot={false}>
      {t("From CIS")}
    </Pill>
  );
}

export function ManagedInCisLink({ path = CIS_CONSOLE_PATH, label = "Edit in CIS" }: { path?: string; label?: string }) {
  const tx = useTx();
  return (
    <a
      href={`${CIS_ADMIN_URL}${path}`}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 text-type-caption font-medium text-accent-deep hover:underline"
    >
      {tx(label)} <ExternalLink size={12} />
    </a>
  );
}
