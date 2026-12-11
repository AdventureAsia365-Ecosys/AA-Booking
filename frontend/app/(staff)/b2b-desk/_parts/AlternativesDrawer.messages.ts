// app/(staff)/b2b-desk/_parts/AlternativesDrawer.messages.ts
// AA-1365: the English and Vietnamese text of AlternativesDrawer.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      " · {0} night(s)": (...a: unknown[]) => ` · ${a[0]} night(s)`,
      "{0} traveller(s)": (...a: unknown[]) => `${a[0]} traveller(s)`,
      "declined at": "declined at",
      "A whole tour: choose its operator on the trip plan.": "A whole tour: choose its operator on the trip plan.",
      "No other supplier of the same class here yet.": "No other supplier of the same class here yet.",
      "{0} stars": (...a: unknown[]) => `${a[0]} stars`,
      "No rate on that date": "No rate on that date",
      "Offer recorded: send the text to the agency": "Offer recorded: send the text to the agency",
      "Alternatives for {0}": (...a: unknown[]) => `Alternatives for ${a[0]}`,
      "Offer to the agency ({0})": (...a: unknown[]) => `Offer to the agency (${a[0]})`,
      "{0} declined. Same class, other suppliers; the agency picks one by quoting it again.": (...a: unknown[]) =>
        `${a[0]} declined. Same class, other suppliers; the agency picks one by quoting it again.`,
      "Text for the agency": "Text for the agency",
      "A draft: edit it before you send it to the agency.": "A draft: edit it before you send it to the agency.",
      Alternatives: "Alternatives",
    },
    {
      " · {0} night(s)": (...a: unknown[]) => ` · ${a[0]} đêm`,
      "{0} traveller(s)": (...a: unknown[]) => `${a[0]} khách`,
      "declined at": "bị từ chối ở giá",
      "A whole tour: choose its operator on the trip plan.": "Cả tour: chọn đơn vị chạy tour trên trip plan.",
      "No other supplier of the same class here yet.": "Chưa có nhà cung cấp khác cùng hạng ở đây.",
      "{0} stars": (...a: unknown[]) => `${a[0]} sao`,
      "No rate on that date": "Chưa có giá ngày đó",
      "Offer recorded: send the text to the agency": "Đã ghi đề xuất: gửi nội dung cho đại lý",
      "Alternatives for {0}": (...a: unknown[]) => `Phương án thay thế cho ${a[0]}`,
      "Offer to the agency ({0})": (...a: unknown[]) => `Đề xuất cho đại lý (${a[0]})`,
      "{0} declined. Same class, other suppliers; the agency picks one by quoting it again.": (...a: unknown[]) =>
        `${a[0]} đã từ chối. Cùng hạng, nhà cung cấp khác; đại lý chọn bằng cách báo giá lại.`,
      "Text for the agency": "Nội dung gửi đại lý",
      "A draft: edit it before you send it to the agency.": "Bản nháp: sửa lại trước khi gửi cho đại lý.",
      Alternatives: "Phương án thay thế",
    },
  ),
);
