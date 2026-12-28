// app/(staff)/cases/[code]/CaseActivity.messages.ts
// AA-1319: the text of CaseActivity.tsx. The keys are the English text (kit core/i18n.ts); the phrasebook registers the
// Vietnamese side (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "Activity": "Activity",
      "Status changes and every staff edit on this case and its versions.": "Status changes and every staff edit on this case and its versions.",
      "the case activity": "the case activity",
      "Nothing recorded yet.": "Nothing recorded yet.",
      "System": "System",
      "Loading…": "Loading…",
      "Show older": "Show older",
      "Status: {0} → {1}": (...a: unknown[]) => `Status: ${a[0]} → ${a[1]}`,
      "Status: {0}": (...a: unknown[]) => `Status: ${a[0]}`,
    },
    {
      "Activity": "Hoạt động",
      "Status changes and every staff edit on this case and its versions.": "Các lần đổi trạng thái và mọi chỉnh sửa của nhân viên trên hồ sơ này và các phiên bản.",
      "the case activity": "hoạt động của hồ sơ",
      "Nothing recorded yet.": "Chưa có gì được ghi.",
      "System": "Hệ thống",
      "Loading…": "Đang tải…",
      "Show older": "Xem cũ hơn",
      "Status: {0} → {1}": (...a: unknown[]) => `Trạng thái: ${a[0]} → ${a[1]}`,
      "Status: {0}": (...a: unknown[]) => `Trạng thái: ${a[0]}`,
    },
  ),
);
