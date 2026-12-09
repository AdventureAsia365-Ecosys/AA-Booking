// app/(staff)/suppliers/_parts/SupplierReadiness.messages.ts
// AA-1324: the English and Vietnamese text of SupplierReadiness.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Readiness": "Readiness",
    "Contract": "Contract",
    "Rates": "Rates",
    "Bank account": "Bank account",
    "Bookings to send": "Bookings to send",
    "None in force": "None in force",
    "{0} draft(s) wait to be published": (...a: unknown[]) => `${a[0]} draft(s) wait to be published`,
    "In force, open-ended": "In force, open-ended",
    "{0} in force": (...a: unknown[]) => `${a[0]} in force`,
    "In force until": "In force until",
    "Ends soon:": "Ends soon:",
    "{0} in force today": (...a: unknown[]) => `${a[0]} in force today`,
    "None in force today": "None in force today",
    "Approved": "Approved",
    "Waits for approval": "Waits for approval",
    "A new account waits for approval": "A new account waits for approval",
    "None on file": "None on file",
    "{0} not yet requested": (...a: unknown[]) => `${a[0]} not yet requested`,
    "Nothing to send": "Nothing to send",
  },
  {
    "Readiness": "Mức sẵn sàng",
    "Contract": "Hợp đồng",
    "Rates": "Giá",
    "Bank account": "Tài khoản ngân hàng",
    "Bookings to send": "Booking cần gửi",
    "None in force": "Không có hợp đồng đang áp dụng",
    "{0} draft(s) wait to be published": (...a: unknown[]) => `${a[0]} bản nháp chờ xuất bản`,
    "In force, open-ended": "Đang áp dụng, không thời hạn",
    "{0} in force": (...a: unknown[]) => `${a[0]} đang áp dụng`,
    "In force until": "Áp dụng đến",
    "Ends soon:": "Sắp hết hạn:",
    "{0} in force today": (...a: unknown[]) => `${a[0]} đang áp dụng hôm nay`,
    "None in force today": "Hôm nay không có giá nào áp dụng",
    "Approved": "Đã duyệt",
    "Waits for approval": "Chờ duyệt",
    "A new account waits for approval": "Một tài khoản mới đang chờ duyệt",
    "None on file": "Chưa có",
    "{0} not yet requested": (...a: unknown[]) => `${a[0]} chưa gửi yêu cầu`,
    "Nothing to send": "Không có gì cần gửi",
  },
  ),
);
