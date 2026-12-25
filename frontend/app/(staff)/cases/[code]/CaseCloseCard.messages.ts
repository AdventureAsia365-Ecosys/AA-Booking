// app/(staff)/cases/[code]/CaseCloseCard.messages.ts
// The English and Vietnamese text of CaseCloseCard.tsx (kit core/i18n.ts). The keys are the English text; the
// phrasebook registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "Close and settle": "Close and settle",
      "Closed and settled": "Closed and settled",
      Closed: "Closed",
      "Ready to close": "Ready to close",
      "{0} open": (...a: unknown[]) => `${a[0]} open`,
      "A completed trip is closed once every supplier bill and every agency invoice of it is paid. Closing stores the final margin; it cannot be undone.":
        "A completed trip is closed once every supplier bill and every agency invoice of it is paid. Closing stores the final margin; it cannot be undone.",
      "The final margin of this trip, stored when it was closed.": "The final margin of this trip, stored when it was closed.",
      "What still blocks the close": "What still blocks the close",
      "Supplier bill {0} ({1}) is not paid yet": (...a: unknown[]) => `Supplier bill ${a[0]} (${a[1]}) is not paid yet`,
      "Supplier booking {0} ({1}) has no supplier bill yet": (...a: unknown[]) => `Supplier booking ${a[0]} (${a[1]}) has no supplier bill yet`,
      "The cancellation fee of booking {0} ({1}) has no supplier bill yet": (...a: unknown[]) =>
        `The cancellation fee of booking ${a[0]} (${a[1]}) has no supplier bill yet`,
      "Agency invoice {0} is not paid yet": (...a: unknown[]) => `Agency invoice ${a[0]} is not paid yet`,
      "A draft agency invoice is not issued yet": "A draft agency invoice is not issued yet",
      "The agency has not been invoiced for this booking": "The agency has not been invoiced for this booking",
      "The agency has not been invoiced for the whole booking yet (the balance is not billed)":
        "The agency has not been invoiced for the whole booking yet (the balance is not billed)",
      "The trip has no currency": "The trip has no currency",
      "No approved FX rate for {0}": (...a: unknown[]) => `No approved FX rate for ${a[0]}`,
      "This trip is not a confirmed agency booking: it has nothing to settle.":
        "This trip is not a confirmed agency booking: it has nothing to settle.",
      due: "due",
      "Received from the agency": "Received from the agency",
      "Paid to suppliers": "Paid to suppliers",
      "Share of departure costs": "Share of departure costs",
      Margin: "Margin",
      "Margin if closed now": "Margin if closed now",
      "Closed by {0}": (...a: unknown[]) => `Closed by ${a[0]}`,
      "Close trip": "Close trip",
      "Close trip {0}": (...a: unknown[]) => `Close trip ${a[0]}`,
      "The margin is stored as shown and every supplier bill of the trip stays as it was paid. A closed trip cannot be reopened.":
        "The margin is stored as shown and every supplier bill of the trip stays as it was paid. A closed trip cannot be reopened.",
      "Trip {0} closed": (...a: unknown[]) => `Trip ${a[0]} closed`,
      "Something went wrong": "Something went wrong",
    },
    {
      "Close and settle": "Đóng và quyết toán",
      "Closed and settled": "Đã đóng và quyết toán",
      Closed: "Đã đóng",
      "Ready to close": "Sẵn sàng đóng",
      "{0} open": (...a: unknown[]) => `${a[0]} mục còn mở`,
      "A completed trip is closed once every supplier bill and every agency invoice of it is paid. Closing stores the final margin; it cannot be undone.":
        "Chuyến đã hoàn tất chỉ được đóng khi mọi hoá đơn nhà cung cấp và mọi hoá đơn gửi đại lý của chuyến đã thanh toán. Đóng chuyến lưu biên lợi nhuận cuối cùng; không hoàn tác được.",
      "The final margin of this trip, stored when it was closed.": "Biên lợi nhuận cuối cùng của chuyến, lưu lúc đóng chuyến.",
      "What still blocks the close": "Những gì còn chặn việc đóng chuyến",
      "Supplier bill {0} ({1}) is not paid yet": (...a: unknown[]) => `Hoá đơn nhà cung cấp ${a[0]} (${a[1]}) chưa thanh toán`,
      "Supplier booking {0} ({1}) has no supplier bill yet": (...a: unknown[]) =>
        `Đặt dịch vụ ${a[0]} (${a[1]}) chưa có hoá đơn nhà cung cấp`,
      "The cancellation fee of booking {0} ({1}) has no supplier bill yet": (...a: unknown[]) =>
        `Phí huỷ của đặt dịch vụ ${a[0]} (${a[1]}) chưa có hoá đơn nhà cung cấp`,
      "Agency invoice {0} is not paid yet": (...a: unknown[]) => `Hoá đơn đại lý ${a[0]} chưa được thanh toán`,
      "A draft agency invoice is not issued yet": "Một hoá đơn đại lý còn ở dạng nháp, chưa phát hành",
      "The agency has not been invoiced for this booking": "Đại lý chưa được xuất hoá đơn cho booking này",
      "The agency has not been invoiced for the whole booking yet (the balance is not billed)":
        "Đại lý chưa được xuất hoá đơn cho toàn bộ booking (phần còn lại chưa được lập hoá đơn)",
      "The trip has no currency": "Chuyến chưa có tiền tệ",
      "No approved FX rate for {0}": (...a: unknown[]) => `Chưa có tỷ giá được duyệt cho ${a[0]}`,
      "This trip is not a confirmed agency booking: it has nothing to settle.":
        "Chuyến này không phải booking đại lý đã xác nhận: không có gì để quyết toán.",
      due: "hạn",
      "Received from the agency": "Đã nhận từ đại lý",
      "Paid to suppliers": "Đã trả nhà cung cấp",
      "Share of departure costs": "Phần chi phí chuyến khởi hành chung",
      Margin: "Biên lợi nhuận",
      "Margin if closed now": "Biên lợi nhuận nếu đóng bây giờ",
      "Closed by {0}": (...a: unknown[]) => `Đóng bởi ${a[0]}`,
      "Close trip": "Đóng chuyến",
      "Close trip {0}": (...a: unknown[]) => `Đóng chuyến ${a[0]}`,
      "The margin is stored as shown and every supplier bill of the trip stays as it was paid. A closed trip cannot be reopened.":
        "Biên lợi nhuận được lưu như hiển thị và mọi hoá đơn nhà cung cấp của chuyến giữ nguyên như đã thanh toán. Chuyến đã đóng không mở lại được.",
      "Trip {0} closed": (...a: unknown[]) => `Đã đóng chuyến ${a[0]}`,
      "Something went wrong": "Đã có lỗi xảy ra",
    },
  ),
);
