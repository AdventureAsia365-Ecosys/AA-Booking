// app/(staff)/agency-billing/_parts/IssueSelected.messages.ts
// AA-1321: the English and Vietnamese text of IssueSelected.tsx (kit core/i18n.ts). The keys are the English text; the
// phrasebook registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Issue the selected invoices": "Issue the selected invoices",
    "Issue invoices": "Issue invoices",
    "Numbers taken:": "Numbers taken:",
    "Total before tax": "Total before tax",
    "Due date of each invoice: from that agency's payment terms": "Due date of each invoice: from that agency's payment terms",
    "Issuing takes the next gap-free invoice number and freezes the issuer, bill-to and tax rule. It cannot be undone: a mistake can only be voided, and the number stays used.": "Issuing takes the next gap-free invoice number and freezes the issuer, bill-to and tax rule. It cannot be undone: a mistake can only be voided, and the number stays used.",
    "Left out: the currency is not enabled": "Left out: the currency is not enabled",
    "{0} of {1} done. Keep this page open.": (...a: unknown[]) => `${a[0]} of ${a[1]} done. Keep this page open.`,
    "{0} of {1} invoices issued": (...a: unknown[]) => `${a[0]} of ${a[1]} invoices issued`,
    "The run stopped at the first error that was not about one draft. The drafts after it were not sent.": "The run stopped at the first error that was not about one draft. The drafts after it were not sent.",
    "Issued as {0}": (...a: unknown[]) => `Issued as ${a[0]}`,
    "Issued": "Issued",
    "Not tried": "Not tried",
    "Not issued: {0}": (...a: unknown[]) => `Not issued: ${a[0]}`,
    "No clear answer: {0}": (...a: unknown[]) => `No clear answer: ${a[0]}`,
    "Check this invoice": "Check this invoice",
    "Close": "Close",
  },
  {
    "Issue the selected invoices": "Phát hành các hoá đơn đã chọn",
    "Issue invoices": "Phát hành hoá đơn",
    "Numbers taken:": "Số hoá đơn sẽ dùng:",
    "Total before tax": "Tổng trước thuế",
    "Due date of each invoice: from that agency's payment terms": "Hạn của từng hoá đơn: theo điều khoản thanh toán của đại lý đó",
    "Issuing takes the next gap-free invoice number and freezes the issuer, bill-to and tax rule. It cannot be undone: a mistake can only be voided, and the number stays used.": "Phát hành sẽ lấy số hoá đơn liên tục kế tiếp và cố định bên phát hành, bên nhận hoá đơn và quy tắc thuế. Không thể hoàn tác: nếu sai chỉ có thể huỷ bỏ, và số hoá đơn vẫn bị dùng.",
    "Left out: the currency is not enabled": "Không phát hành: tiền tệ chưa bật",
    "{0} of {1} done. Keep this page open.": (...a: unknown[]) => `Đã xong ${a[0]} trên ${a[1]}. Hãy giữ trang này mở.`,
    "{0} of {1} invoices issued": (...a: unknown[]) => `Đã phát hành ${a[0]} trên ${a[1]} hoá đơn`,
    "The run stopped at the first error that was not about one draft. The drafts after it were not sent.": "Lượt chạy dừng ở lỗi đầu tiên không thuộc riêng một bản nháp. Các bản nháp sau đó chưa được gửi.",
    "Issued as {0}": (...a: unknown[]) => `Đã phát hành với số ${a[0]}`,
    "Issued": "Đã phát hành",
    "Not tried": "Chưa thử",
    "Not issued: {0}": (...a: unknown[]) => `Chưa phát hành: ${a[0]}`,
    "No clear answer: {0}": (...a: unknown[]) => `Chưa rõ kết quả: ${a[0]}`,
    "Check this invoice": "Kiểm tra hoá đơn này",
    "Close": "Đóng",
  },
  ),
);
