// app/(staff)/suppliers/_parts/SupplierAnswersPending.messages.ts
// S309 UAT: the English and Vietnamese text of SupplierAnswersPending.tsx (kit core/i18n.ts). The keys are the English
// text; the phrasebook registers the Vietnamese side.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Trip case": "Trip case",
    "Supplier": "Supplier",
    "Booking": "Booking",
    "Service date": "Service date",
    "Asked": "Asked",
    "Late": "Late",
    "Waiting for a supplier's answer": "Waiting for a supplier's answer",
    "Supplier bookings of open trip cases that were requested and have no answer yet. Answer them on the trip case's Suppliers tab.": "Supplier bookings of open trip cases that were requested and have no answer yet. Answer them on the trip case's Suppliers tab.",
    "Supplier bookings of open trip cases that were requested and have no answer yet; late after {0} days (Pricing > Policy). Answer them on the trip case's Suppliers tab.": (...a: unknown[]) => `Supplier bookings of open trip cases that were requested and have no answer yet; late after ${a[0]} days (Pricing > Policy). Answer them on the trip case's Suppliers tab.`,
    "{0} waiting": (...a: unknown[]) => `${a[0]} waiting`,
    "Could not load the bookings": "Could not load the bookings",
    "No supplier answer is pending": "No supplier answer is pending",
    "Every requested booking has its answer.": "Every requested booking has its answer.",
  },
  {
    "Trip case": "Hồ sơ chuyến đi",
    "Supplier": "Nhà cung cấp",
    "Booking": "Booking",
    "Service date": "Ngày dịch vụ",
    "Asked": "Đã hỏi",
    "Late": "Trễ",
    "Waiting for a supplier's answer": "Chờ nhà cung cấp trả lời",
    "Supplier bookings of open trip cases that were requested and have no answer yet. Answer them on the trip case's Suppliers tab.": "Đặt chỗ nhà cung cấp của các hồ sơ đang mở đã gửi yêu cầu và chưa có trả lời. Ghi trả lời ở thẻ Nhà cung cấp của hồ sơ chuyến đi.",
    "Supplier bookings of open trip cases that were requested and have no answer yet; late after {0} days (Pricing > Policy). Answer them on the trip case's Suppliers tab.": (...a: unknown[]) => `Đặt chỗ nhà cung cấp của các hồ sơ đang mở đã gửi yêu cầu và chưa có trả lời; trễ sau ${a[0]} ngày (Pricing > Policy). Ghi trả lời ở thẻ Nhà cung cấp của hồ sơ chuyến đi.`,
    "{0} waiting": (...a: unknown[]) => `${a[0]} đang chờ`,
    "Could not load the bookings": "Không tải được đặt chỗ",
    "No supplier answer is pending": "Không có trả lời nào của nhà cung cấp đang chờ",
    "Every requested booking has its answer.": "Mọi đặt chỗ đã gửi yêu cầu đều đã có trả lời.",
  },
  ),
);
