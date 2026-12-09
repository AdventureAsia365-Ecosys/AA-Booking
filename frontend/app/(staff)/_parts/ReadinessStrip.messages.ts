// app/(staff)/_parts/ReadinessStrip.messages.ts
// AA-1324: the English and Vietnamese text of ReadinessStrip.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Ready": "Ready",
    "Needs a look": "Needs a look",
    "Missing": "Missing",
  },
  {
    "Ready": "Sẵn sàng",
    "Needs a look": "Cần xem lại",
    "Missing": "Còn thiếu",
  },
  ),
);
