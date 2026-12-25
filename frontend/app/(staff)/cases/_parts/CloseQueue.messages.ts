// app/(staff)/cases/_parts/CloseQueue.messages.ts
// The English and Vietnamese text of CloseQueue.tsx (kit core/i18n.ts). The keys are the English text; the phrasebook
// registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "To close": "To close",
      "Ready to close": "Ready to close",
      "Supplier bill not paid": "Supplier bill not paid",
      "Supplier bill missing": "Supplier bill missing",
      "Agency invoice not paid": "Agency invoice not paid",
      "Agency not invoiced": "Agency not invoiced",
      "Balance not invoiced": "Balance not invoiced",
      "Margin: no FX rate": "Margin: no FX rate",
      "Margin: no trip currency": "Margin: no trip currency",
      "No confirmed agency booking": "No confirmed agency booking",
      "The agency has not been invoiced for this booking": "The agency has not been invoiced for this booking",
      "The balance is not invoiced yet": "The balance is not invoiced yet",
      "The trip has no currency, so the margin cannot be recorded": "The trip has no currency, so the margin cannot be recorded",
      "No confirmed agency booking: nothing to settle": "No confirmed agency booking: nothing to settle",
      "Supplier bill {0} ({1}) is not paid yet": (...a: unknown[]) => `Supplier bill ${a[0]} (${a[1]}) is not paid yet`,
      "Supplier booking {0} ({1}) has no supplier bill yet": (...a: unknown[]) => `Supplier booking ${a[0]} (${a[1]}) has no supplier bill yet`,
      "The cancellation fee of booking {0} ({1}) has no supplier bill yet": (...a: unknown[]) =>
        `The cancellation fee of booking ${a[0]} (${a[1]}) has no supplier bill yet`,
      "Agency invoice {0} is not paid yet": (...a: unknown[]) => `Agency invoice ${a[0]} is not paid yet`,
      "A draft agency invoice is not issued yet": "A draft agency invoice is not issued yet",
      "No approved FX rate for {0}, so the margin cannot be recorded": (...a: unknown[]) =>
        `No approved FX rate for ${a[0]}, so the margin cannot be recorded`,
      Trip: "Trip",
      "B2B agency": "B2B agency",
      Ended: "Ended",
      "What blocks the close": "What blocks the close",
      Sales: "Sales",
      "Close trip": "Close trip",
      "Close trip {0}": (...a: unknown[]) => `Close trip ${a[0]}`,
      "Trip {0} closed": (...a: unknown[]) => `Trip ${a[0]} closed`,
      "Completed agency trips not closed yet, oldest first. A trip closes once every supplier bill and agency invoice of it is paid; closing records the final margin.":
        "Completed agency trips not closed yet, oldest first. A trip closes once every supplier bill and agency invoice of it is paid; closing records the final margin.",
      "Search trip case code": "Search trip case code",
      "Blocked by": "Blocked by",
      "Every trip to close": "Every trip to close",
      "Could not load the trips to close": "Could not load the trips to close",
      "No trip matches": "No trip matches",
      "Every completed trip is closed": "Every completed trip is closed",
      "A trip appears here the day after it ends, until it is closed.":
        "A trip appears here the day after it ends, until it is closed.",
      "Something went wrong": "Something went wrong",
      "The final margin is stored and every supplier bill of the trip stays as it was paid. A closed trip cannot be reopened.":
        "The final margin is stored and every supplier bill of the trip stays as it was paid. A closed trip cannot be reopened.",
    },
    {
      "To close": "Cần đóng",
      "Ready to close": "Sẵn sàng đóng",
      "Supplier bill not paid": "Hoá đơn nhà cung cấp chưa trả",
      "Supplier bill missing": "Thiếu hoá đơn nhà cung cấp",
      "Agency invoice not paid": "Hoá đơn đại lý chưa thu",
      "Agency not invoiced": "Chưa xuất hoá đơn cho đại lý",
      "Balance not invoiced": "Chưa xuất hoá đơn phần còn lại",
      "Margin: no FX rate": "Biên lợi nhuận: thiếu tỷ giá",
      "Margin: no trip currency": "Biên lợi nhuận: chuyến chưa có tiền tệ",
      "No confirmed agency booking": "Không có đặt chỗ đại lý đã xác nhận",
      "The agency has not been invoiced for this booking": "Chưa xuất hoá đơn cho đại lý cho đặt chỗ này",
      "The balance is not invoiced yet": "Phần còn lại chưa được xuất hoá đơn",
      "The trip has no currency, so the margin cannot be recorded":
        "Chuyến chưa có tiền tệ nên chưa ghi được biên lợi nhuận",
      "No confirmed agency booking: nothing to settle": "Không có đặt chỗ đại lý đã xác nhận: không có gì để quyết toán",
      "Supplier bill {0} ({1}) is not paid yet": (...a: unknown[]) => `Hoá đơn nhà cung cấp ${a[0]} (${a[1]}) chưa được trả`,
      "Supplier booking {0} ({1}) has no supplier bill yet": (...a: unknown[]) =>
        `Đặt dịch vụ ${a[0]} (${a[1]}) chưa có hoá đơn nhà cung cấp`,
      "The cancellation fee of booking {0} ({1}) has no supplier bill yet": (...a: unknown[]) =>
        `Phí huỷ của đặt dịch vụ ${a[0]} (${a[1]}) chưa có hoá đơn nhà cung cấp`,
      "Agency invoice {0} is not paid yet": (...a: unknown[]) => `Hoá đơn đại lý ${a[0]} chưa được thanh toán`,
      "A draft agency invoice is not issued yet": "Một hoá đơn đại lý nháp chưa được phát hành",
      "No approved FX rate for {0}, so the margin cannot be recorded": (...a: unknown[]) =>
        `Chưa có tỷ giá được duyệt cho ${a[0]} nên chưa ghi được biên lợi nhuận`,
      Trip: "Chuyến",
      "B2B agency": "Đại lý B2B",
      Ended: "Kết thúc",
      "What blocks the close": "Điều đang chặn việc đóng",
      Sales: "Kinh doanh",
      "Close trip": "Đóng chuyến",
      "Close trip {0}": (...a: unknown[]) => `Đóng chuyến ${a[0]}`,
      "Trip {0} closed": (...a: unknown[]) => `Đã đóng chuyến ${a[0]}`,
      "Completed agency trips not closed yet, oldest first. A trip closes once every supplier bill and agency invoice of it is paid; closing records the final margin.":
        "Các chuyến đại lý đã hoàn tất nhưng chưa đóng, cũ nhất trước. Chuyến được đóng khi mọi hoá đơn nhà cung cấp và hoá đơn đại lý của chuyến đã thanh toán; đóng chuyến ghi biên lợi nhuận cuối cùng.",
      "Search trip case code": "Tìm mã hồ sơ chuyến",
      "Blocked by": "Bị chặn bởi",
      "Every trip to close": "Mọi chuyến cần đóng",
      "Could not load the trips to close": "Không tải được các chuyến cần đóng",
      "No trip matches": "Không có chuyến nào khớp",
      "Every completed trip is closed": "Mọi chuyến đã hoàn tất đều đã đóng",
      "A trip appears here the day after it ends, until it is closed.":
        "Chuyến xuất hiện ở đây từ ngày sau khi kết thúc, cho tới khi được đóng.",
      "Something went wrong": "Đã có lỗi",
      "The final margin is stored and every supplier bill of the trip stays as it was paid. A closed trip cannot be reopened.":
        "Biên lợi nhuận cuối cùng được lưu và mọi hoá đơn nhà cung cấp của chuyến giữ nguyên như khi đã trả. Chuyến đã đóng không mở lại được.",
    },
  ),
);
