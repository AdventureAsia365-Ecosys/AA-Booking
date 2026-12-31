// ui/local/Sidebar.messages.ts
// AA-1128 (B5): the English and Vietnamese text of Sidebar.tsx (kit core/i18n.ts). The keys are the English
// text; the phrasebook registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Adventure Asia Booking: Today": "Adventure Asia Booking: Today",
    "Adventure Asia Booking, go to Today": "Adventure Asia Booking, go to Today",
    "Booking": "Booking",
    "Primary": "Primary",
    "Sign out": "Sign out",
    "Expand sidebar ([)": "Expand sidebar ([)",
    "Collapse sidebar ([)": "Collapse sidebar ([)",
    "Expand sidebar": "Expand sidebar",
    "Collapse sidebar": "Collapse sidebar",
    "Collapse or expand the sidebar": "Collapse or expand the sidebar",
    "Collapse": "Collapse",
  },
  {
    "Adventure Asia Booking: Today": "Adventure Asia Booking: Hôm nay",
    "Adventure Asia Booking, go to Today": "Adventure Asia Booking, tới Hôm nay",
    "Booking": "Booking",
    "Primary": "Điều hướng chính",
    "Sign out": "Đăng xuất",
    "Expand sidebar ([)": "Mở rộng thanh bên ([)",
    "Collapse sidebar ([)": "Thu gọn thanh bên ([)",
    "Expand sidebar": "Mở rộng thanh bên",
    "Collapse sidebar": "Thu gọn thanh bên",
    "Collapse or expand the sidebar": "Thu gọn hoặc mở rộng thanh bên",
    "Collapse": "Thu gọn",
  },
  ),
);
