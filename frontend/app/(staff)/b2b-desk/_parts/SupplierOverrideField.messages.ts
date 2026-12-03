// app/(staff)/b2b-desk/_parts/SupplierOverrideField.messages.ts
// AA-1358: the English and Vietnamese text of SupplierOverrideField.tsx (kit core/i18n.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Accept without the supplier's confirmation": "Accept without the supplier's confirmation",
    "Book before every supplier confirmed": "Book before every supplier confirmed",
    "Administrator only. Leave empty to wait for the supplier. A reason of at least {0} characters is kept in the audit log.": (...a: unknown[]) => `Administrator only. Leave empty to wait for the supplier. A reason of at least ${a[0]} characters is kept in the audit log.`,
  },
  {
    "Accept without the supplier's confirmation": "Chấp nhận khi chưa có xác nhận của nhà cung cấp",
    "Book before every supplier confirmed": "Đặt khi chưa đủ xác nhận của nhà cung cấp",
    "Administrator only. Leave empty to wait for the supplier. A reason of at least {0} characters is kept in the audit log.": (...a: unknown[]) => `Chỉ dành cho quản trị viên. Để trống để chờ nhà cung cấp. Lý do tối thiểu ${a[0]} ký tự được lưu trong nhật ký kiểm tra.`,
  },
  ),
);
