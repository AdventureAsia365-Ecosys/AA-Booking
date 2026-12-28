// app/(staff)/suppliers/_parts/ContractsWithoutTiers.messages.ts
// AA-1486: the English and Vietnamese text of ContractsWithoutTiers.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "No cancellation tiers": "No cancellation tiers",
    "Without them the system cannot work out what the supplier charges when a booking is cancelled: staff must find the fee by hand. Published terms never change.": "Without them the system cannot work out what the supplier charges when a booking is cancelled: staff must find the fee by hand. Published terms never change.",
    "Reason for publishing without cancellation tiers": "Reason for publishing without cancellation tiers",
    "Published without cancellation tiers": "Published without cancellation tiers",
    "When a booking under one of these contracts is cancelled, staff find the supplier's fee by hand. Agree the tiers with the supplier for the next contract.": "When a booking under one of these contracts is cancelled, staff find the supplier's fee by hand. Agree the tiers with the supplier for the next contract.",
    "The list of contracts without cancellation tiers could not load. {0}": (...a: unknown[]) => `The list of contracts without cancellation tiers could not load. ${a[0]}`,
    "Show all {0}": (...a: unknown[]) => `Show all ${a[0]}`,
    "to": "to",
    "open-ended": "open-ended",
    "Reason: {0}": (...a: unknown[]) => `Reason: ${a[0]}`,
    "No reason recorded": "No reason recorded",
  },
  {
    "No cancellation tiers": "Chưa có các mức phí hủy",
    "Without them the system cannot work out what the supplier charges when a booking is cancelled: staff must find the fee by hand. Published terms never change.": "Thiếu các mức này, hệ thống không tính được khoản nhà cung cấp thu khi hủy booking: nhân viên phải tự tìm mức phí. Điều khoản đã công bố không thay đổi được.",
    "Reason for publishing without cancellation tiers": "Lý do công bố khi chưa có các mức phí hủy",
    "Published without cancellation tiers": "Đã công bố nhưng chưa có các mức phí hủy",
    "When a booking under one of these contracts is cancelled, staff find the supplier's fee by hand. Agree the tiers with the supplier for the next contract.": "Khi hủy một booking thuộc các hợp đồng này, nhân viên phải tự tìm phí của nhà cung cấp. Hãy thống nhất các mức phí hủy với nhà cung cấp cho hợp đồng kế tiếp.",
    "The list of contracts without cancellation tiers could not load. {0}": (...a: unknown[]) => `Không tải được danh sách hợp đồng chưa có các mức phí hủy. ${a[0]}`,
    "Show all {0}": (...a: unknown[]) => `Hiện tất cả ${a[0]}`,
    "to": "đến",
    "open-ended": "không thời hạn",
    "Reason: {0}": (...a: unknown[]) => `Lý do: ${a[0]}`,
    "No reason recorded": "Chưa ghi lý do",
  },
  ),
);
