// app/(staff)/cases/[code]/PretravelCard.messages.ts
// AA-1363: the English and Vietnamese text of PretravelCard.tsx (kit core/i18n.ts). The keys are the English text;
// the phrasebook registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "Ready to travel": "Ready to travel",
      Ready: "Ready",
      "{0} open": (...a: unknown[]) => `${a[0]} open`,
      "The trip moves to Pre-departure and On trip only when every line and supplier booking is confirmed and the supplier bookings of the trip were reconfirmed close to the start.":
        "The trip moves to Pre-departure and On trip only when every line and supplier booking is confirmed and the supplier bookings of the trip were reconfirmed close to the start.",
      "What still blocks the trip": "What still blocks the trip",
      "Line {0} is still on the B2B desk": (...a: unknown[]) => `Line ${a[0]} is still on the B2B desk`,
      "Tour line {0} has no confirmed supplier booking": (...a: unknown[]) =>
        `Tour line ${a[0]} has no confirmed supplier booking`,
      "{0} waits for the supplier": (...a: unknown[]) => `${a[0]} waits for the supplier`,
      "Item {0} has no supplier booking": (...a: unknown[]) => `Item ${a[0]} has no supplier booking`,
      "Tour component {0} has no supplier booking": (...a: unknown[]) => `Tour component ${a[0]} has no supplier booking`,
      "{0} is not ready": (...a: unknown[]) => `${a[0]} is not ready`,
      "Every line and supplier booking is confirmed.": "Every line and supplier booking is confirmed.",
      "Reconfirm each supplier booking of the trip from {0} days before the start": (...a: unknown[]) =>
        `Reconfirm each supplier booking of the trip from ${a[0]} days before the start`,
      "Supplier bookings to reconfirm": "Supplier bookings to reconfirm",
      "{0} is not reconfirmed yet": (...a: unknown[]) => `${a[0]} is not reconfirmed yet`,
      Reconfirm: "Reconfirm",
      "{0} reconfirmed": (...a: unknown[]) => `${a[0]} reconfirmed`,
    },
    {
      "Ready to travel": "Sẵn sàng khởi hành",
      Ready: "Sẵn sàng",
      "{0} open": (...a: unknown[]) => `Còn ${a[0]} mục mở`,
      "The trip moves to Pre-departure and On trip only when every line and supplier booking is confirmed and the supplier bookings of the trip were reconfirmed close to the start.":
        "Chuyến chỉ sang Chuẩn bị khởi hành và Đang đi khi mọi dòng và booking nhà cung cấp đã xác nhận, và các booking nhà cung cấp của chuyến đã được xác nhận lại sát ngày đi.",
      "What still blocks the trip": "Những gì còn chặn chuyến",
      "Line {0} is still on the B2B desk": (...a: unknown[]) => `Dòng ${a[0]} còn trên B2B desk`,
      "Tour line {0} has no confirmed supplier booking": (...a: unknown[]) =>
        `Dòng tour ${a[0]} chưa có booking nhà cung cấp đã xác nhận`,
      "{0} waits for the supplier": (...a: unknown[]) => `${a[0]} đang chờ nhà cung cấp`,
      "Item {0} has no supplier booking": (...a: unknown[]) => `Mục ${a[0]} chưa có booking nhà cung cấp`,
      "Tour component {0} has no supplier booking": (...a: unknown[]) =>
        `Thành phần tour ${a[0]} chưa có booking nhà cung cấp`,
      "{0} is not ready": (...a: unknown[]) => `${a[0]} chưa sẵn sàng`,
      "Every line and supplier booking is confirmed.": "Mọi dòng và booking nhà cung cấp đã xác nhận.",
      "Reconfirm each supplier booking of the trip from {0} days before the start": (...a: unknown[]) =>
        `Xác nhận lại từng booking nhà cung cấp của chuyến từ ${a[0]} ngày trước ngày bắt đầu`,
      "Supplier bookings to reconfirm": "Booking nhà cung cấp cần xác nhận lại",
      "{0} is not reconfirmed yet": (...a: unknown[]) => `${a[0]} chưa được xác nhận lại`,
      Reconfirm: "Xác nhận lại",
      "{0} reconfirmed": (...a: unknown[]) => `Đã xác nhận lại ${a[0]}`,
    },
  ),
);
