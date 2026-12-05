// app/(staff)/agency-billing/_parts/TermsBasisNote.messages.ts
// AA-1361: the English and Vietnamese text of TermsBasisNote.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Payment terms": "Payment terms",
    "DMC terms: {0}": (...a: unknown[]) => `DMC terms: ${a[0]}`,
    "DMC terms": "DMC terms",
    "AA default": "AA default",
    "Deposit {0} %, due {1}": (...a: unknown[]) => `Deposit ${a[0]} %, due ${a[1]}`,
    "Balance due {0} ({1} days before departure)": (...a: unknown[]) => `Balance due ${a[0]} (${a[1]} days before departure)`,
    "Balance due {0} days before departure": (...a: unknown[]) => `Balance due ${a[0]} days before departure`,
  },
  {
    "Payment terms": "Điều khoản thanh toán",
    "DMC terms: {0}": (...a: unknown[]) => `Theo điều khoản DMC: ${a[0]}`,
    "DMC terms": "Theo điều khoản DMC",
    "AA default": "Mặc định của AA",
    "Deposit {0} %, due {1}": (...a: unknown[]) => `Cọc ${a[0]} %, hạn ${a[1]}`,
    "Balance due {0} ({1} days before departure)": (...a: unknown[]) => `Phần còn lại hạn ${a[0]} (${a[1]} ngày trước ngày đi)`,
    "Balance due {0} days before departure": (...a: unknown[]) => `Phần còn lại hạn ${a[0]} ngày trước ngày đi`,
  },
  ),
);
