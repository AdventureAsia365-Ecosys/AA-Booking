// app/(staff)/cases/[code]/AmendmentsCard.messages.ts
// AA-1365: the English and Vietnamese text of AmendmentsCard.tsx (kit core/i18n.ts). The keys are the English text;
// the phrasebook registers the Vietnamese side for text kept in module-level tables (the reason labels).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "Dates and party": "Dates and party",
      "Change dates or party": "Change dates or party",
      "No change asked.": "No change asked.",
      "Waiting for suppliers": "Waiting for suppliers",
      Applied: "Applied",
      Withdrawn: "Withdrawn",
      "Start {0} → {1}, party {2} → {3}": (...a: unknown[]) => `Start ${a[0]} → ${a[1]}, party ${a[2]} → ${a[3]}`,
      "Price {0} → {1}": (...a: unknown[]) => `Price ${a[0]} → ${a[1]}`,
      "Line {0}: {1}": (...a: unknown[]) => `Line ${a[0]}: ${a[1]}`,
      Apply: "Apply",
      "Apply (waiting for suppliers)": "Apply (waiting for suppliers)",
      Withdraw: "Withdraw",
      "{0} applied; the agency is told the new price": (...a: unknown[]) =>
        `${a[0]} applied; the agency is told the new price`,
      "{0} withdrawn": (...a: unknown[]) => `${a[0]} withdrawn`,
      "{0} asked of the suppliers": (...a: unknown[]) => `${a[0]} asked of the suppliers`,
      "Ask the suppliers": "Ask the suppliers",
      "Preview the new price": "Preview the new price",
      "The booking is priced again and its suppliers asked again. It keeps its dates and price until every supplier said yes and you apply the change.":
        "The booking is priced again and its suppliers asked again. It keeps its dates and price until every supplier said yes and you apply the change.",
      "New start date": "New start date",
      "Empty keeps the dates": "Empty keeps the dates",
      Adults: "Adults",
      "Empty keeps the party": "Empty keeps the party",
      "Children's ages": "Children's ages",
      "One age per child, for example 4, 9. Needed when a hotel prices children by age.":
        "One age per child, for example 4, 9. Needed when a hotel prices children by age.",
      Children: "Children",
      Infants: "Infants",
      Reason: "Reason",
      "Note (optional)": "Note (optional)",
      "Kept in the booking's history": "Kept in the booking's history",
      "New price {0} (now {1}) from {2}, at AA's contract rates; a supplier may confirm another price.": (
        ...a: unknown[]
      ) => `New price ${a[0]} (now ${a[1]}) from ${a[2]}, at AA's contract rates; a supplier may confirm another price.`,
      "The client asked": "The client asked",
      "The agency asked": "The agency asked",
      Other: "Other",
    },
    {
      "Dates and party": "Ngày và số khách",
      "Change dates or party": "Đổi ngày hoặc số khách",
      "No change asked.": "Chưa có yêu cầu đổi.",
      "Waiting for suppliers": "Chờ nhà cung cấp",
      Applied: "Đã áp dụng",
      Withdrawn: "Đã rút",
      "Start {0} → {1}, party {2} → {3}": (...a: unknown[]) => `Khởi hành ${a[0]} → ${a[1]}, khách ${a[2]} → ${a[3]}`,
      "Price {0} → {1}": (...a: unknown[]) => `Giá ${a[0]} → ${a[1]}`,
      "Line {0}: {1}": (...a: unknown[]) => `Dòng ${a[0]}: ${a[1]}`,
      Apply: "Áp dụng",
      "Apply (waiting for suppliers)": "Áp dụng (đang chờ nhà cung cấp)",
      Withdraw: "Rút yêu cầu",
      "{0} applied; the agency is told the new price": (...a: unknown[]) =>
        `Đã áp dụng ${a[0]}; đại lý được báo giá mới`,
      "{0} withdrawn": (...a: unknown[]) => `Đã rút ${a[0]}`,
      "{0} asked of the suppliers": (...a: unknown[]) => `Đã hỏi nhà cung cấp cho ${a[0]}`,
      "Ask the suppliers": "Hỏi nhà cung cấp",
      "Preview the new price": "Xem trước giá mới",
      "The booking is priced again and its suppliers asked again. It keeps its dates and price until every supplier said yes and you apply the change.":
        "Booking được tính giá lại và hỏi lại nhà cung cấp. Booking giữ ngày và giá cũ cho tới khi mọi nhà cung cấp đồng ý và bạn áp dụng thay đổi.",
      "New start date": "Ngày khởi hành mới",
      "Empty keeps the dates": "Để trống thì giữ ngày cũ",
      Adults: "Người lớn",
      "Empty keeps the party": "Để trống thì giữ số khách cũ",
      "Children's ages": "Tuổi của trẻ em",
      "One age per child, for example 4, 9. Needed when a hotel prices children by age.":
        "Mỗi trẻ một tuổi, ví dụ 4, 9. Cần khi khách sạn tính giá trẻ em theo tuổi.",
      Children: "Trẻ em",
      Infants: "Em bé",
      Reason: "Lý do",
      "Note (optional)": "Ghi chú (không bắt buộc)",
      "Kept in the booking's history": "Lưu trong lịch sử booking",
      "New price {0} (now {1}) from {2}, at AA's contract rates; a supplier may confirm another price.": (
        ...a: unknown[]
      ) => `Giá mới ${a[0]} (hiện ${a[1]}) từ ${a[2]}, theo giá hợp đồng của AA; nhà cung cấp có thể xác nhận giá khác.`,
      "The client asked": "Khách yêu cầu",
      "The agency asked": "Đại lý yêu cầu",
      Other: "Khác",
    },
  ),
);
