// ui/local/Topbar.messages.ts
// AA-1128 (B5): the English and Vietnamese text of Topbar.tsx (kit core/i18n.ts). The keys are the English
// text; the phrasebook registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Open navigation menu": "Open navigation menu",
    "Booking": "Booking",
    "Search pages and trip cases…": "Search pages and trip cases…",
    "Search pages…": "Search pages…",
    "Ctrl K": "Ctrl K",
    "Search": "Search",
    "Theme: {0}. Click for {1}": (...a: unknown[]) => `Theme: ${a[0]}. Click for ${a[1]}`,
    "Theme: {0}. Switch to {1}": (...a: unknown[]) => `Theme: ${a[0]}. Switch to ${a[1]}`,
    "Account menu": "Account menu",
    "Settings": "Settings",
    "Open CIS admin": "Open CIS admin",
    "Sign out": "Sign out",
    "Light": "Light",
    "Dark": "Dark",
    "System": "System",
  },
  {
    "Open navigation menu": "Mở menu điều hướng",
    "Booking": "Booking",
    "Search pages and trip cases…": "Tìm trang và hồ sơ chuyến đi…",
    "Search pages…": "Tìm trang…",
    "Ctrl K": "Ctrl K",
    "Search": "Tìm kiếm",
    "Theme: {0}. Click for {1}": (...a: unknown[]) => `Chủ đề: ${a[0]}. Bấm để chuyển sang ${a[1]}`,
    "Theme: {0}. Switch to {1}": (...a: unknown[]) => `Chủ đề: ${a[0]}. Chuyển sang ${a[1]}`,
    "Account menu": "Menu tài khoản",
    "Settings": "Cài đặt",
    "Open CIS admin": "Mở trang quản trị CIS",
    "Sign out": "Đăng xuất",
    "Light": "Sáng",
    "Dark": "Tối",
    "System": "Hệ thống",
  },
  ),
);
