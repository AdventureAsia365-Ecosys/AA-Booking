// ui/booking/SimulatedPill.tsx — AA-1471: the label of a simulated price (the pilot rehearsal, Dev only). The API says
// it (simulated_label, "simulated - rehearsal"); a real price has none and shows nothing.
import { Pill } from "./StatusBadge";

export function SimulatedPill({ label }: { label?: string | null }) {
  return label ? <Pill tone="warning">{label}</Pill> : null;
}
