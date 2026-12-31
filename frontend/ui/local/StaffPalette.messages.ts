// ui/local/StaffPalette.messages.ts
// AA-1293: the English and Vietnamese text of StaffPalette.tsx (kit core/i18n.ts). The keys are the English text; the
// phrasebook registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts). The rest of
// the palette's words are the kit's.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Custom trip": "Custom trip",
    "Trip cases": "Trip cases",
    "Global search": "Global search",
    "Search pages and trip cases…": "Search pages and trip cases…",
    "Search pages…": "Search pages…",
  },
  {
    "Custom trip": "Chuyến đi theo yêu cầu",
    "Trip cases": "Hồ sơ chuyến đi",
    "Global search": "Tìm kiếm chung",
    "Search pages and trip cases…": "Tìm trang và hồ sơ chuyến đi…",
    "Search pages…": "Tìm trang…",
  },
  ),
);
