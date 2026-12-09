// app/(staff)/_parts/RecentActivity.messages.ts
// AA-1324: the English and Vietnamese text of RecentActivity.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Recent activity": "Recent activity",
    "Nothing recorded yet.": "Nothing recorded yet.",
    "Staff": "Staff",
    "System": "System",
    "Showing the latest {0}": (...a: unknown[]) => `Showing the latest ${a[0]}`,
    "Open in audit log": "Open in audit log",
  },
  {
    "Recent activity": "Hoạt động gần đây",
    "Nothing recorded yet.": "Chưa có gì được ghi.",
    "Staff": "Nhân viên",
    "System": "Hệ thống",
    "Showing the latest {0}": (...a: unknown[]) => `Đang hiện ${a[0]} mục mới nhất`,
    "Open in audit log": "Mở trong nhật ký kiểm toán",
  },
  ),
);
