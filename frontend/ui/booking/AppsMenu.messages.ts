// ui/booking/AppsMenu.messages.ts
// AA-1390: the English and Vietnamese text of AppsMenu.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Apps": "Apps",
    "Booking": "Booking",
    "You are here": "You are here",
    "CIS console": "CIS console",
    "CIS console: content, tenants, staff and platform (opens in a new tab)": "CIS console: content, tenants, staff and platform (opens in a new tab)",
    "Number waiting: not known": "Number waiting: not known",
    "opens in a new tab": "opens in a new tab",
    "{0} waiting for you": (...a: unknown[]) => `${a[0]} waiting for you`,
  },
  {
    "Apps": "Ứng dụng",
    "Booking": "Booking",
    "You are here": "Bạn đang ở đây",
    "CIS console": "Bảng điều khiển CIS",
    "CIS console: content, tenants, staff and platform (opens in a new tab)": "Bảng điều khiển CIS: nội dung, tenant, nhân viên và nền tảng (mở trong thẻ mới)",
    "Number waiting: not known": "Số việc đang chờ: chưa biết",
    "opens in a new tab": "mở trong thẻ mới",
    "{0} waiting for you": (...a: unknown[]) => `${a[0]} việc đang chờ bạn`,
  },
  ),
);
