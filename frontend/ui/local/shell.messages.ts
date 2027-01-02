// ui/local/shell.messages.ts
// The English and Vietnamese text Booking gives the kit AppShell (useBookingShell.tsx, StaffCard.tsx); the kit has its own
// for the rest. The labels of the menu are in nav.messages.ts. The keys are the English text; the phrasebook registers the
// Vietnamese side for the bottom bar's table (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Adventure Asia Booking: Today": "Adventure Asia Booking: Today",
    "Adventure Asia Booking, go to Today": "Adventure Asia Booking, go to Today",
    "Booking": "Booking",
    "Cases": "Cases",
    "Alerts": "Alerts",
    "{0} unread": (...a: unknown[]) => `${a[0]} unread`,
    "Settings": "Settings",
    "Open CIS admin": "Open CIS admin",
    "Sign out": "Sign out",
    "Language": "Language",
    "Theme": "Theme",
    "Light": "Light",
    "Dark": "Dark",
    "System": "System",
  },
  {
    "Adventure Asia Booking: Today": "Adventure Asia Booking: Hôm nay",
    "Adventure Asia Booking, go to Today": "Adventure Asia Booking, tới Hôm nay",
    "Booking": "Booking",
    "Cases": "Hồ sơ",
    "Alerts": "Cảnh báo",
    "{0} unread": (...a: unknown[]) => `${a[0]} chưa đọc`,
    "Settings": "Cài đặt",
    "Open CIS admin": "Mở trang quản trị CIS",
    "Sign out": "Đăng xuất",
    "Language": "Ngôn ngữ",
    "Theme": "Chủ đề",
    "Light": "Sáng",
    "Dark": "Tối",
    "System": "Hệ thống",
  },
  ),
);
