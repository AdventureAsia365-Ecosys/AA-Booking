// app/(staff)/suppliers/_parts/ContractPaymentTerms.messages.ts
// AA-1361: the English and Vietnamese text of ContractPaymentTerms.tsx and its checks (kit core/i18n.ts). The keys are
// the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "When this contract prices a booking, the agency's deposit and balance dates follow these fields (the strictest when several suppliers). Empty: the AA default.": "When this contract prices a booking, the agency's deposit and balance dates follow these fields (the strictest when several suppliers). Empty: the AA default.",
    "Loading the payment terms…": "Loading the payment terms…",
    "Deposit %": "Deposit %",
    "Deposit due (days after the supplier confirms)": "Deposit due (days after the supplier confirms)",
    "Balance due (days before the service)": "Balance due (days before the service)",
    "Or on credit (days after the service)": "Or on credit (days after the service)",
    "Days are whole numbers from 0 to 365.": "Days are whole numbers from 0 to 365.",
    "The deposit is a % above 0, at most 100.": "The deposit is a % above 0, at most 100.",
    "A deposit needs both its % and the days after confirmation it is due.": "A deposit needs both its % and the days after confirmation it is due.",
    "Fill either the balance before the service or the credit after it, not both.": "Fill either the balance before the service or the credit after it, not both.",
  },
  {
    "When this contract prices a booking, the agency's deposit and balance dates follow these fields (the strictest when several suppliers). Empty: the AA default.": "Khi hợp đồng này tính giá một booking, hạn cọc và hạn phần còn lại của đại lý theo các ô này (lấy điều khoản chặt nhất khi có nhiều nhà cung cấp). Để trống: theo mặc định của AA.",
    "Loading the payment terms…": "Đang tải điều khoản thanh toán…",
    "Deposit %": "Cọc %",
    "Deposit due (days after the supplier confirms)": "Hạn cọc (số ngày sau khi nhà cung cấp xác nhận)",
    "Balance due (days before the service)": "Hạn phần còn lại (số ngày trước dịch vụ)",
    "Or on credit (days after the service)": "Hoặc công nợ (số ngày sau dịch vụ)",
    "Days are whole numbers from 0 to 365.": "Số ngày là số nguyên từ 0 đến 365.",
    "The deposit is a % above 0, at most 100.": "Cọc là % lớn hơn 0, tối đa 100.",
    "A deposit needs both its % and the days after confirmation it is due.": "Cọc cần cả % và số ngày đến hạn sau khi xác nhận.",
    "Fill either the balance before the service or the credit after it, not both.": "Chỉ điền một trong hai: phần còn lại trước dịch vụ hoặc công nợ sau dịch vụ.",
  },
  ),
);
