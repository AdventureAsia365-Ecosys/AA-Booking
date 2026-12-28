// app/(staff)/cases/[code]/RequestSelected.messages.ts
// AA-1319: the text of RequestSelected.tsx. The keys are the English text (kit core/i18n.ts); the phrasebook registers the
// Vietnamese side (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "Request selected ({0})": (...a: unknown[]) => `Request selected (${a[0]})`,
      "Requesting…": "Requesting…",
      "{0} already requested or closed: skipped": (...a: unknown[]) => `${a[0]} already requested or closed: skipped`,
      "Select a line that is still To request": "Select a line that is still To request",
      "This records that you asked the suppliers. It sends no e-mail.": "This records that you asked the suppliers. It sends no e-mail.",
      "{0} supplier bookings marked as requested": (...a: unknown[]) => (a[0] === 1 ? `1 supplier booking marked as requested` : `${a[0]} supplier bookings marked as requested`),
      "{0} supplier bookings could not be requested. They are still selected.": (...a: unknown[]) => (a[0] === 1 ? `1 supplier booking could not be requested. It is still selected.` : `${a[0]} supplier bookings could not be requested. They are still selected.`),
    },
    {
      "Request selected ({0})": (...a: unknown[]) => `Yêu cầu các dòng đã chọn (${a[0]})`,
      "Requesting…": "Đang ghi yêu cầu…",
      "{0} already requested or closed: skipped": (...a: unknown[]) => `${a[0]} dòng đã yêu cầu hoặc đã đóng: bỏ qua`,
      "Select a line that is still To request": "Chọn một dòng còn ở trạng thái Cần gửi yêu cầu",
      "This records that you asked the suppliers. It sends no e-mail.": "Thao tác này ghi nhận bạn đã hỏi nhà cung cấp. Hệ thống không gửi e-mail.",
      "{0} supplier bookings marked as requested": (...a: unknown[]) => `Đã ghi ${a[0]} booking nhà cung cấp là đã yêu cầu`,
      "{0} supplier bookings could not be requested. They are still selected.": (...a: unknown[]) => `${a[0]} booking nhà cung cấp chưa ghi được yêu cầu. Các dòng này vẫn đang được chọn.`,
    },
  ),
);
