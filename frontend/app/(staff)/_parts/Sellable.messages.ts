// app/(staff)/_parts/Sellable.messages.ts
// AA-1325 / AA-1326: the English and Vietnamese text of Sellable.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Sellable": "Sellable",
    "Not sellable": "Not sellable",
    "Inactive": "Inactive",
    "Supplier inactive": "Supplier inactive",
    "No rate in force": "No rate in force",
    "No room type": "No room type",
    "Draft": "Draft",
    "Retired": "Retired",
    "No place": "No place",
    "No price in force": "No price in force",
    "Service inactive": "Service inactive",
    "No customer text": "No customer text",
    "{0} rate(s) in force": (...a: unknown[]) => `${a[0]} rate(s) in force`,
  },
  {
    "Sellable": "Bán được",
    "Not sellable": "Chưa bán được",
    "Inactive": "Ngưng hoạt động",
    "Supplier inactive": "Nhà cung cấp ngừng hoạt động",
    "No rate in force": "Không có giá đang áp dụng",
    "No room type": "Chưa có loại phòng",
    "Draft": "Bản nháp",
    "Retired": "Đã ngừng dùng",
    "No place": "Chưa có địa điểm",
    "No price in force": "Chưa có giá hiệu lực",
    "Service inactive": "Dịch vụ ngừng hoạt động",
    "No customer text": "Chưa có nội dung cho khách",
    "{0} rate(s) in force": (...a: unknown[]) => `${a[0]} giá đang áp dụng`,
  },
  ),
);
