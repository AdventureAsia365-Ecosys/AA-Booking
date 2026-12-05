// app/(staff)/cases/[code]/BookingTermsNote.messages.ts
// AA-1361: the English and Vietnamese text of BookingTermsNote.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    Invoice: "Invoice",
    "(draft)": "(draft)",
    "due {0}": (...a: unknown[]) => `due ${a[0]}`,
  },
  {
    Invoice: "Hoá đơn",
    "(draft)": "(nháp)",
    "due {0}": (...a: unknown[]) => `hạn ${a[0]}`,
  },
  ),
);
