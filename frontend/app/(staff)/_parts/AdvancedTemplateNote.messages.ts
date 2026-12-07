// app/(staff)/_parts/AdvancedTemplateNote.messages.ts
// AA-1382: the English and Vietnamese text of AdvancedTemplateNote.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(defineMessages(
  {
    "Advanced": "Advanced",
    "Pilot FIT: use DMC package prices on Price setup (one row per tour, the DMC's net per person). This file is for hotels, services and prices entered item by item.":
      "Pilot FIT: use DMC package prices on Price setup (one row per tour, the DMC's net per person). This file is for hotels, services and prices entered item by item.",
    "Open Price setup": "Open Price setup",
  },
  {
    "Advanced": "Nâng cao",
    "Pilot FIT: use DMC package prices on Price setup (one row per tour, the DMC's net per person). This file is for hotels, services and prices entered item by item.":
      "Tour FIT thí điểm: dùng Giá gói của DMC ở Thiết lập giá (mỗi tour một dòng, giá net mỗi khách của DMC). File này dành cho khách sạn, dịch vụ và giá nhập từng mục.",
    "Open Price setup": "Mở Thiết lập giá",
  },
));
