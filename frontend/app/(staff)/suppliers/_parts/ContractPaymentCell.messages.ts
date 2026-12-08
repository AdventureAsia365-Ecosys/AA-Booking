// app/(staff)/suppliers/_parts/ContractPaymentCell.messages.ts
// AA-1355: the English and Vietnamese text of ContractPaymentCell.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "paid {0} days after the service": (...a: unknown[]) => `paid ${a[0]} days after the service`,
    "balance {0} days before the service": (...a: unknown[]) => `balance ${a[0]} days before the service`,
    "deposit {0}%": (...a: unknown[]) => `deposit ${a[0]}%`,
    "deposit {0}% due {1} days after the supplier confirms": (...a: unknown[]) => `deposit ${a[0]}% due ${a[1]} days after the supplier confirms`,
    "deposit {0}% due {1} business days after AA confirms": (...a: unknown[]) => `deposit ${a[0]}% due ${a[1]} business days after AA confirms`,
    "The contract leaves these values empty, so a booking it prices takes the AA default (agency terms and Pricing > Policy).": "The contract leaves these values empty, so a booking it prices takes the AA default (agency terms and Pricing > Policy).",
    "AA default": "AA default",
  },
  {
    "paid {0} days after the service": (...a: unknown[]) => `trả ${a[0]} ngày sau dịch vụ`,
    "balance {0} days before the service": (...a: unknown[]) => `phần còn lại ${a[0]} ngày trước dịch vụ`,
    "deposit {0}%": (...a: unknown[]) => `cọc ${a[0]}%`,
    "deposit {0}% due {1} days after the supplier confirms": (...a: unknown[]) => `cọc ${a[0]}%, hạn ${a[1]} ngày sau khi nhà cung cấp xác nhận`,
    "deposit {0}% due {1} business days after AA confirms": (...a: unknown[]) => `cọc ${a[0]}%, hạn ${a[1]} ngày làm việc sau khi AA xác nhận`,
    "The contract leaves these values empty, so a booking it prices takes the AA default (agency terms and Pricing > Policy).": "Hợp đồng để trống các giá trị này, nên booking do hợp đồng tính giá lấy mặc định của AA (điều khoản đại lý và Pricing > Policy).",
    "AA default": "Mặc định AA",
  },
  ),
);
