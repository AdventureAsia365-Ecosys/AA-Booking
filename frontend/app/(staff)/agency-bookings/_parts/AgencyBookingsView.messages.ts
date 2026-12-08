// app/(staff)/agency-bookings/_parts/AgencyBookingsView.messages.ts
// The English and Vietnamese text of AgencyBookingsView.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Agency bookings": "Agency bookings",
    "Bookings AA staff enter for an agency that wrote by e-mail or chat. A price below the floor waits for a second person.": "Bookings AA staff enter for an agency that wrote by e-mail or chat. A price below the floor waits for a second person.",
    "B2B desk": "B2B desk",
    "Show test data": "Show test data",
    "{0} price(s) below the floor wait for approval": (...a: unknown[]) => `${a[0]} price(s) below the floor wait for approval`,
  },
  {
    "Agency bookings": "Đặt chỗ của đại lý",
    "Bookings AA staff enter for an agency that wrote by e-mail or chat. A price below the floor waits for a second person.": "Đặt chỗ do nhân viên AA nhập cho đại lý gửi yêu cầu qua e-mail hoặc chat. Giá dưới mức sàn chờ người thứ hai duyệt.",
    "B2B desk": "Bàn B2B",
    "Show test data": "Hiện dữ liệu thử",
    "{0} price(s) below the floor wait for approval": (...a: unknown[]) => `${a[0]} giá dưới mức sàn đang chờ duyệt`,
  },
  ),
);
