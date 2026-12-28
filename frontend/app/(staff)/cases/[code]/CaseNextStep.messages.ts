// app/(staff)/cases/[code]/CaseNextStep.messages.ts
// AA-1319: the text of CaseNextStep.tsx. The keys are the English text (kit core/i18n.ts); the phrasebook registers the
// Vietnamese side (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "Next step": "Next step",
      "Loading the next step": "Loading the next step",
      "Create {0} supplier bookings": (...a: unknown[]) => (a[0] === 1 ? `Create 1 supplier booking` : `Create ${a[0]} supplier bookings`),
      "Request {0} supplier bookings": (...a: unknown[]) => (a[0] === 1 ? `Request 1 supplier booking` : `Request ${a[0]} supplier bookings`),
      "Answer the agency line": "Answer the agency line",
      "Record {0} supplier answers": (...a: unknown[]) => (a[0] === 1 ? `Record 1 supplier answer` : `Record ${a[0]} supplier answers`),
      "Resolve {0} open items": (...a: unknown[]) => (a[0] === 1 ? `Resolve 1 open item` : `Resolve ${a[0]} open items`),
      "Reconfirm {0} supplier bookings": (...a: unknown[]) => (a[0] === 1 ? `Reconfirm 1 supplier booking` : `Reconfirm ${a[0]} supplier bookings`),
      "Check and close the trip": "Check and close the trip",
      "{0} sold items have no supplier booking yet.": (...a: unknown[]) => (a[0] === 1 ? `1 sold item has no supplier booking yet.` : `${a[0]} sold items have no supplier booking yet.`),
      "{0} supplier bookings are still to request.": (...a: unknown[]) => (a[0] === 1 ? `1 supplier booking is still to request.` : `${a[0]} supplier bookings are still to request.`),
      "An agency line waits for an answer on the B2B desk.": "An agency line waits for an answer on the B2B desk.",
      "{0} supplier bookings wait for the supplier's answer.": (...a: unknown[]) => (a[0] === 1 ? `1 supplier booking waits for the supplier's answer.` : `${a[0]} supplier bookings wait for the supplier's answer.`),
      "{0} open items keep the trip from being ready.": (...a: unknown[]) => (a[0] === 1 ? `1 open item keeps the trip from being ready.` : `${a[0]} open items keep the trip from being ready.`),
      "{0} supplier bookings are to be reconfirmed before the start.": (...a: unknown[]) => (a[0] === 1 ? `1 supplier booking is to be reconfirmed before the start.` : `${a[0]} supplier bookings are to be reconfirmed before the start.`),
      "The trip is over and not closed yet.": "The trip is over and not closed yet.",
      "Nothing waits on you now": "Nothing waits on you now",
    },
    {
      "Next step": "Bước tiếp theo",
      "Loading the next step": "Đang tải bước tiếp theo",
      "Create {0} supplier bookings": (...a: unknown[]) => `Tạo ${a[0]} booking nhà cung cấp`,
      "Request {0} supplier bookings": (...a: unknown[]) => `Yêu cầu ${a[0]} booking nhà cung cấp`,
      "Answer the agency line": "Trả lời dòng của đại lý",
      "Record {0} supplier answers": (...a: unknown[]) => `Ghi ${a[0]} câu trả lời của nhà cung cấp`,
      "Resolve {0} open items": (...a: unknown[]) => `Xử lý ${a[0]} mục còn mở`,
      "Reconfirm {0} supplier bookings": (...a: unknown[]) => `Xác nhận lại ${a[0]} booking nhà cung cấp`,
      "Check and close the trip": "Kiểm tra và đóng chuyến",
      "{0} sold items have no supplier booking yet.": (...a: unknown[]) => `${a[0]} mục đã bán chưa có booking nhà cung cấp.`,
      "{0} supplier bookings are still to request.": (...a: unknown[]) => `Còn ${a[0]} booking nhà cung cấp cần gửi yêu cầu.`,
      "An agency line waits for an answer on the B2B desk.": "Một dòng của đại lý đang chờ trả lời trên B2B desk.",
      "{0} supplier bookings wait for the supplier's answer.": (...a: unknown[]) => `${a[0]} booking đang chờ nhà cung cấp trả lời.`,
      "{0} open items keep the trip from being ready.": (...a: unknown[]) => `Còn ${a[0]} mục mở khiến chuyến chưa sẵn sàng.`,
      "{0} supplier bookings are to be reconfirmed before the start.": (...a: unknown[]) => `${a[0]} booking nhà cung cấp cần xác nhận lại trước ngày đi.`,
      "The trip is over and not closed yet.": "Chuyến đã kết thúc nhưng chưa đóng.",
      "Nothing waits on you now": "Hiện không có gì chờ bạn",
    },
  ),
);
