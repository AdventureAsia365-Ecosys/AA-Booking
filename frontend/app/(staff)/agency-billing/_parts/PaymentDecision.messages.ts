// app/(staff)/agency-billing/_parts/PaymentDecision.messages.ts
// AA-1321: the English and Vietnamese text of PaymentDecision.tsx (kit core/i18n.ts). The keys are the English text; the
// phrasebook registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Payment approved": "Payment approved",
    "Payment rejected": "Payment rejected",
    "Another person approves": "Another person approves",
    "Approve": "Approve",
    "Reject": "Reject",
    "Recorded as a business-owner self-approval": "Recorded as a business-owner self-approval",
    "Business-owner self-approval": "Business-owner self-approval",
    "Reject payment": "Reject payment",
    "The payment will not count. Say why (for example: not on the bank statement).": "The payment will not count. Say why (for example: not on the bank statement).",
    "Reason": "Reason",
    "Reason: {0}": (...a: unknown[]) => `Reason: ${a[0]}`,
    "Approved by": "Approved by",
    "Rejected by": "Rejected by",
    "A staff member": "A staff member",
  },
  {
    "Payment approved": "Đã duyệt thanh toán",
    "Payment rejected": "Đã từ chối thanh toán",
    "Another person approves": "Người khác sẽ duyệt",
    "Approve": "Duyệt",
    "Reject": "Từ chối",
    "Recorded as a business-owner self-approval": "Được ghi nhận là chủ doanh nghiệp tự duyệt",
    "Business-owner self-approval": "Chủ doanh nghiệp tự duyệt",
    "Reject payment": "Từ chối thanh toán",
    "The payment will not count. Say why (for example: not on the bank statement).": "Khoản thanh toán sẽ không được tính. Hãy nêu lý do (ví dụ: không có trong sao kê ngân hàng).",
    "Reason": "Lý do",
    "Reason: {0}": (...a: unknown[]) => `Lý do: ${a[0]}`,
    "Approved by": "Người duyệt",
    "Rejected by": "Người từ chối",
    "A staff member": "Một nhân viên",
  },
  ),
);
