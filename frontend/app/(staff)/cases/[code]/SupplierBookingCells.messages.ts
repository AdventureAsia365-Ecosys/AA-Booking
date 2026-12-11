// app/(staff)/cases/[code]/SupplierBookingCells.messages.ts
// The English and Vietnamese text of SupplierBookingCells.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Download {0} (link valid 5 minutes)": (...a: unknown[]) => `Download ${a[0]} (link valid 5 minutes)`,
    "Voucher": "Voucher",
    "Confirmation": "Confirmation",
    "Answer recorded by {0}": (...a: unknown[]) => `Answer recorded by ${a[0]}`,
    "From {0}": (...a: unknown[]) => `From ${a[0]}`,
    "Create orders skips a booking without a net. Edit the booking to add it.": "Create orders skips a booking without a net. Edit the booking to add it.",
    "Enter the net before the PO": "Enter the net before the PO",
    "Enter the net before the supplier bill": "Enter the net before the supplier bill",
    "From {0} answered": (...a: unknown[]) => `From ${a[0]} answered`,
    "Check it against the DMC's reply to the booking request or PO and edit it if it differs.": "Check it against the DMC's reply to the booking request or PO and edit it if it differs.",
    "You changed it: the booking keeps the ref you confirm.": "You changed it: the booking keeps the ref you confirm.",
  },
  {
    "Download {0} (link valid 5 minutes)": (...a: unknown[]) => `Tải ${a[0]} (liên kết hiệu lực 5 phút)`,
    "Voucher": "Voucher",
    "Confirmation": "Xác nhận",
    "Answer recorded by {0}": (...a: unknown[]) => `Câu trả lời do ${a[0]} ghi nhận`,
    "From {0}": (...a: unknown[]) => `Từ ${a[0]}`,
    "Create orders skips a booking without a net. Edit the booking to add it.": "Tạo đơn đặt hàng bỏ qua đặt chỗ chưa có giá net. Sửa đặt chỗ để thêm giá net.",
    "Enter the net before the PO": "Nhập giá net trước khi tạo PO",
    "Enter the net before the supplier bill": "Nhập giá net trước khi có hoá đơn nhà cung cấp",
    "From {0} answered": (...a: unknown[]) => `Từ ${a[0]}, trả lời ngày`,
    "Check it against the DMC's reply to the booking request or PO and edit it if it differs.": "Đối chiếu với phản hồi của DMC cho yêu cầu đặt chỗ hoặc PO và sửa nếu khác.",
    "You changed it: the booking keeps the ref you confirm.": "Bạn đã sửa: đặt chỗ giữ mã bạn xác nhận.",
  },
  ),
);
