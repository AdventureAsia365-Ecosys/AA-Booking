// app/(staff)/cases/[code]/DoubleDinnerNote.messages.ts
// AA-1369: the English and Vietnamese text of DoubleDinnerNote.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Possible double dinner": "Possible double dinner",
    "Line {0}, {1}: the hotel night is on {2} and a dinner or meal service is also priced that day.": (...a: unknown[]) =>
      `Line ${a[0]}, ${a[1]}: the hotel night is on ${a[2]} and a dinner or meal service is also priced that day.`,
    "The price is as quoted. Check with the supplier which dinner the travellers get.": "The price is as quoted. Check with the supplier which dinner the travellers get.",
  },
  {
    "Possible double dinner": "Có thể trùng bữa tối",
    "Line {0}, {1}: the hotel night is on {2} and a dinner or meal service is also priced that day.": (...a: unknown[]) =>
      `Dòng ${a[0]}, ${a[1]}: đêm khách sạn tính gói ${a[2]} và trong ngày còn tính thêm một bữa tối hoặc dịch vụ ăn.`,
    "The price is as quoted. Check with the supplier which dinner the travellers get.": "Giá giữ nguyên như đã báo. Hỏi nhà cung cấp xem khách dùng bữa tối nào.",
  },
  ),
);
