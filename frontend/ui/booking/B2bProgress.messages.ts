// ui/booking/B2bProgress.messages.ts
// AA-1319: the text of B2bProgress.tsx. The keys are the English text (kit core/i18n.ts); the phrasebook registers the
// Vietnamese side (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "Trip case progress": "Trip case progress",
      "Agency confirmed": "Agency confirmed",
      "Suppliers confirmed": "Suppliers confirmed",
      "Ready to travel": "Ready to travel",
      "On trip": "On trip",
      "Completed": "Completed",
      "done": "done",
      "open again": "open again",
    },
    {
      "Trip case progress": "Tiến độ hồ sơ chuyến đi",
      "Agency confirmed": "Đại lý đã xác nhận",
      "Suppliers confirmed": "Nhà cung cấp đã xác nhận",
      "Ready to travel": "Sẵn sàng khởi hành",
      "On trip": "Đang đi",
      "Completed": "Hoàn thành",
      "done": "xong",
      "open again": "mở lại",
    },
  ),
);
